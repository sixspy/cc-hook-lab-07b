# 争用失败测（角红）：新旧两行保存互相包含的前缀，归属互相覆盖。
# 西卷：并发双请求保存前缀，必须一成一拒（拒回刷），刷新重试后两行都在、归属互不覆盖。
import os, tempfile, threading
from pathlib import Path

os.environ.setdefault('数据目录', tempfile.mkdtemp())
os.environ.setdefault('夹具目录', str(Path(__file__).resolve().parents[2] / 'fixtures'))

import app.db as _db
from app import seed
from app.services import 入队, 订阅, 派发


def 新库():
    _db.数据目录 = Path(tempfile.mkdtemp())
    _db.库路径 = _db.数据目录 / '投递台.db'
    seed.初始化库()


def setup_module():
    新库()


def test_并发双保存互相包含前缀_不得互覆():
    结果 = {}
    闸 = threading.Barrier(2)

    def 存(名, 端点键, 前缀):
        闸.wait()
        try:
            订阅.存订阅({'端点键': 端点键, '主题前缀': 前缀, '基版本': 0})
            结果[名] = '成'
        except 订阅.版本冲突:
            结果[名] = '拒'

    t1 = threading.Thread(target=存, args=('甲窄', 'ep-billing', '订单.已付'))
    t2 = threading.Thread(target=存, args=('乙宽', 'ep-audit', '订单'))
    t1.start(); t2.start(); t1.join(); t2.join()

    # 并发双保存同一基版本：必须一成一拒（拒回刷），不许两行都写进而互相覆盖
    assert sorted(结果.values()) == ['成', '拒'], f'并发保存未拒回刷: {结果}'

    # 被拒方刷新拿新版本后重试，两行都要在
    缺 = '订单.已付' if 结果.get('甲窄') == '拒' else '订单'
    缺端点 = 'ep-billing' if 缺 == '订单.已付' else 'ep-audit'
    订阅.存订阅({'端点键': 缺端点, '主题前缀': 缺, '基版本': 订阅.当前版本()})
    列表 = 订阅.订阅列表()
    前缀集 = {s['主题前缀'] for s in 列表['订阅']}
    assert 前缀集 == {'订单.已付', '订单'}, f'保存后前缀树不完整: {前缀集}'

    # 归属互不覆盖：窄主题事件只进窄，宽前缀不得吞
    ev = 入队.建事件({'事件类型': '订单.已付', '端点键': 'ep-billing', '载荷摘要': 'order=争1'})
    行 = [r for r in 派发.派发列表() if r['事件号'] == ev['事件号']]
    assert len(行) == 1 and 行[0]['端点键'] == 'ep-billing' and 行[0]['命中前缀'] == '订单.已付', \
        f'并发保存后归属被覆盖: {行}'


def test_http并发双请求保存前缀():
    from app.factory import create_app
    app = create_app()
    客户端 = []
    for _ in range(2):
        c = app.test_client()
        r = c.post('/api/登录', json={'账号': 'admin', '密码': '123456'})
        assert r.status_code == 200
        客户端.append(c)
    基版本 = 客户端[0].get('/api/订阅').get_json()['版本']

    回应 = {}
    闸 = threading.Barrier(2)

    def 发(名, 端点键, 前缀):
        闸.wait()
        回应[名] = 客户端[0 if 名 == '甲' else 1].post(
            '/api/订阅', json={'端点键': 端点键, '主题前缀': 前缀, '基版本': 基版本}).status_code

    t1 = threading.Thread(target=发, args=('甲', 'ep-notify', '运单.签收'))
    t2 = threading.Thread(target=发, args=('乙', 'ep-partner', '运单'))
    t1.start(); t2.start(); t1.join(); t2.join()

    assert sorted(回应.values()) == [200, 409], f'并发双请求须一成一拒(拒回刷): {回应}'
    列表 = 客户端[0].get('/api/订阅').get_json()
    新前缀 = {s['主题前缀'] for s in 列表['订阅']} - {'订单.已付', '订单'}
    assert len(新前缀) == 1, f'只有胜者落库，败者须刷新重试: {新前缀}'
