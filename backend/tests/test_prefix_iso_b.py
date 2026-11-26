# 失败测乙（下红）：匹配对账把被吞的影子事件误标成宽前缀应得。
# 东卷：对账必须把宽前缀吞窄留下的影子派发行判为 影子误标，且窄前缀命中数不被冲掉。
import os, tempfile
from pathlib import Path

os.environ.setdefault('数据目录', tempfile.mkdtemp())
os.environ.setdefault('夹具目录', str(Path(__file__).resolve().parents[2] / 'fixtures'))

import app.db as _db
from app import seed
from app.db import 连接
from app.services import 入队, 订阅, 派发
from app.services.时间 import 此刻


def 新库():
    _db.数据目录 = Path(tempfile.mkdtemp())
    _db.库路径 = _db.数据目录 / '投递台.db'
    seed.初始化库()


def setup_module():
    新库()


def _存(端点键, 前缀):
    return 订阅.存订阅({'端点键': 端点键, '主题前缀': 前缀, '基版本': 订阅.当前版本()})


def test_影子事件不得误标宽前缀应得():
    窄 = _存('ep-billing', '订单.已付')
    宽 = _存('ep-audit', '订单')
    ev = 入队.建事件({'事件类型': '订单.已付', '端点键': 'ep-billing', '载荷摘要': 'order=庚影1'})
    eid = ev['事件号']
    # 庚号事故残留：旧匹配器把窄主题事件也派给了宽前缀，留下影子派发行
    conn = 连接()
    try:
        conn.execute(
            "INSERT INTO 派发流水(派记号,事件号,事件类型,端点键,订阅号,命中前缀,落选宽前缀,树版本,决定,时刻)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            ('DSP-shadow-庚', eid, '订单.已付', 'ep-audit', 宽['订阅号'], '订单', '', 0, '前缀命中', 此刻()),
        )
        conn.commit()
    finally:
        conn.close()
    # 另有一条纯宽主题事件，是宽前缀的正当应得（防止对账把宽前缀一棍子打死）
    ev2 = 入队.建事件({'事件类型': '订单.已退', '端点键': 'ep-audit', '载荷摘要': 'order=庚退1'})

    rep = 派发.对账()
    assert rep['是否对齐'] is False, '有影子派发行，对账必须报不齐'
    # 影子行被判 影子误标，绝不能标成宽前缀应得
    影子号 = {s['派记号'] for s in rep['影子误标']}
    assert 'DSP-shadow-庚' in 影子号, f'影子派发行未被识别: {rep}'
    明细 = {d['派记号']: d for d in rep['明细']}
    assert 明细['DSP-shadow-庚']['判定'] == '影子误标'
    assert 明细['DSP-shadow-庚']['判定'] != '应得', '影子事件被误标成宽前缀应得'
    # 窄前缀命中数不被宽前缀冲掉；宽前缀只认自己正当的那一条
    assert rep['命中数'].get(窄['订阅号'], 0) == 1
    assert rep['命中数'].get(宽['订阅号'], 0) == 1, '纯宽主题事件是宽前缀正当应得'
    正当 = [d for d in rep['明细'] if d['事件号'] == ev2['事件号']]
    assert len(正当) == 1 and 正当[0]['判定'] == '应得'
