# 失败测甲（上红）：窄主题被宽前缀吃掉。
# 骨签：宽前缀不得吞掉窄前缀。甲订 订单.已付，乙订 订单；甲的事件不能进乙。
import os, tempfile
from pathlib import Path

os.environ.setdefault('数据目录', tempfile.mkdtemp())
os.environ.setdefault('夹具目录', str(Path(__file__).resolve().parents[2] / 'fixtures'))

import app.db as _db
from app import seed
from app.services import 入队, 夹具, 订阅, 派发


def 新库():
    _db.数据目录 = Path(tempfile.mkdtemp())
    _db.库路径 = _db.数据目录 / '投递台.db'
    seed.初始化库()


def setup_module():
    新库()


def _存(端点键, 前缀):
    return 订阅.存订阅({'端点键': 端点键, '主题前缀': 前缀, '基版本': 订阅.当前版本()})


def test_窄主题不被宽前缀吞_庚号事故复现():
    体 = 夹具.读取('庚号-宽窄前缀样例')
    for s in 体['订阅']:
        _存(s['端点键'], s['主题前缀'])
    for item in 体['事件']:
        入队.建事件(item)

    流水 = 派发.派发列表()
    # 窄主题 订单.已付 的两条事件：只能进甲(ep-billing)，命中窄前缀
    窄事件 = [r for r in 流水 if r['事件类型'] == '订单.已付']
    assert len(窄事件) == 2, f'窄主题两条事件应各有一条派发行: {窄事件}'
    for r in 窄事件:
        assert r['端点键'] == 'ep-billing', f'窄主题被宽前缀吃掉: {r}'
        assert r['命中前缀'] == '订单.已付', f'派发流水须写明命中的窄前缀: {r}'
    # 宽前缀 订单 不得吞掉窄主题事件：乙(ep-audit)一行都不能有
    assert not any(r['端点键'] == 'ep-audit' and r['事件类型'] == '订单.已付' for r in 流水), \
        '宽前缀吞掉了窄前缀的事件'

    # 纯宽主题 订单.已退 只命中宽前缀，只进乙
    宽事件 = [r for r in 流水 if r['事件类型'] == '订单.已退']
    assert len(宽事件) == 1 and 宽事件[0]['端点键'] == 'ep-audit'
    assert 宽事件[0]['命中前缀'] == '订单'

    # 窄前缀的命中数不能被宽前缀冲掉
    列表 = {s['主题前缀']: s for s in 订阅.订阅列表()['订阅']}
    assert 列表['订单.已付']['命中数'] == 2
    assert 列表['订单']['命中数'] == 1
