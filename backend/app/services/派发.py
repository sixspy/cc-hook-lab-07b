"""派发：主题前缀匹配器 + 派发流水 + 匹配对账。

骨签：宽前缀不得吞掉窄前缀。
- 订阅只认主题前缀：按 . 分段，主题 == 前缀 或 主题以 前缀+'.' 开头即命中。
- 窄前缀独占：同一事件只派给命中最长前缀的订阅，更宽的包含前缀落选；
  派发流水写明命中的是哪一条前缀，落选宽前缀一并落账，宽前缀未吞。
- 匹配对账：按派发行自己的树版本账册快照重算应得集合；被吞的影子事件
  判 影子误标，绝不标成宽前缀应得；窄前缀命中数不被宽前缀冲掉。
"""
from __future__ import annotations
import json
import uuid
from app.db import 连接
from app.services.时间 import 此刻


def _规范化(主题) -> str:
    return ".".join(s for s in (x.strip() for x in str(主题 or "").split(".")) if s)


def _命中(主题: str, 前缀: str) -> bool:
    return 主题 == 前缀 or 主题.startswith(前缀 + ".")


def 匹配(主题, 订阅集: list) -> list:
    """窄前缀独占：只返回最长命中前缀的订阅；宽前缀不吞窄前缀的事件。"""
    主题 = _规范化(主题)
    中 = [s for s in 订阅集 if _命中(主题, s["主题前缀"])]
    if not 中:
        return []
    最深 = max(len(s["主题前缀"]) for s in 中)
    return [s for s in 中 if len(s["主题前缀"]) == 最深]


def _当前订阅(conn) -> list:
    return [dict(r) for r in conn.execute(
        "SELECT 订阅号,端点键,主题前缀 FROM 订阅 WHERE 启用=1").fetchall()]


def _版本(conn) -> int:
    return int(conn.execute(
        "SELECT 版本 FROM 前缀树版本 WHERE 键='当前'").fetchone()["版本"])


def 派发登记(conn, 事件号: str, 事件类型: str) -> list:
    """入队同事务登记派发流水：命中哪条前缀、挤掉哪条宽前缀都落账。"""
    订阅集 = _当前订阅(conn)
    中者 = 匹配(事件类型, 订阅集)
    if not 中者:
        return []
    主题 = _规范化(事件类型)
    最深 = max(len(s["主题前缀"]) for s in 中者)
    落选宽 = sorted({s["主题前缀"] for s in 订阅集
                     if _命中(主题, s["主题前缀"]) and len(s["主题前缀"]) < 最深})
    版本 = _版本(conn)
    t = 此刻()
    out = []
    for s in 中者:
        派记号 = f"DSP-{uuid.uuid4().hex[:10]}"
        决定 = "窄前缀独占" if 落选宽 else "前缀命中"
        conn.execute(
            "INSERT INTO 派发流水(派记号,事件号,事件类型,端点键,订阅号,命中前缀,落选宽前缀,树版本,决定,时刻)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (派记号, 事件号, 主题, s["端点键"], s["订阅号"], s["主题前缀"],
             ",".join(落选宽), 版本, 决定, t),
        )
        out.append({"派记号": 派记号, "事件号": 事件号, "端点键": s["端点键"],
                    "订阅号": s["订阅号"], "命中前缀": s["主题前缀"],
                    "落选宽前缀": 落选宽, "树版本": 版本, "决定": 决定})
    return out


def 派发列表() -> list:
    conn = 连接()
    try:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM 派发流水 ORDER BY 时刻 DESC, 派记号 LIMIT 500").fetchall()]
    finally:
        conn.close()


def 事件派发(事件号: str) -> list:
    conn = 连接()
    try:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM 派发流水 WHERE 事件号=? ORDER BY 时刻,派记号", (事件号,)).fetchall()]
    finally:
        conn.close()


def 对账() -> dict:
    """匹配对账：影子事件判误标，不得标成宽前缀应得；命中数按正当行计。"""
    conn = 连接()
    try:
        事件集 = [dict(r) for r in conn.execute("SELECT 事件号,事件类型 FROM 事件").fetchall()]
        流水 = [dict(r) for r in conn.execute("SELECT * FROM 派发流水").fetchall()]
        账册 = {int(r["编号"]): json.loads(r["版本快照"] or "[]")
                for r in conn.execute("SELECT 编号,版本快照 FROM 前缀树账册").fetchall()}
        当前 = _当前订阅(conn)
        按事件: dict[str, list] = {}
        for r in 流水:
            按事件.setdefault(r["事件号"], []).append(r)
        明细, 漏派, 影子 = [], [], []
        命中数: dict[str, int] = {}
        for ev in 事件集:
            行集 = 按事件.get(ev["事件号"], [])
            订阅集 = 账册.get(int(行集[0]["树版本"]), 当前) if 行集 else 当前
            应得 = 匹配(ev["事件类型"], 订阅集)
            应得号 = {s["订阅号"] for s in 应得}
            应得前缀 = {s["主题前缀"] for s in 应得}
            有号 = {r["订阅号"] for r in 行集}
            for s in 应得:
                if s["订阅号"] not in 有号:
                    漏派.append({"事件号": ev["事件号"], "订阅号": s["订阅号"],
                                 "端点键": s["端点键"], "命中前缀": s["主题前缀"]})
            for r in 行集:
                if r["订阅号"] in 应得号 and r["命中前缀"] in 应得前缀:
                    判定 = "应得"
                    命中数[r["订阅号"]] = 命中数.get(r["订阅号"], 0) + 1
                else:
                    判定 = "影子误标"
                    影子.append({"派记号": r["派记号"], "事件号": r["事件号"],
                                 "端点键": r["端点键"], "命中前缀": r["命中前缀"],
                                 "原因": "宽前缀不得吞掉窄前缀：该归属超出窄前缀独占的应得集合"})
                明细.append({"派记号": r["派记号"], "事件号": r["事件号"],
                             "端点键": r["端点键"], "命中前缀": r["命中前缀"], "判定": 判定})
        对齐 = not 漏派 and not 影子
        return {
            "时刻": 此刻(),
            "是否对齐": 对齐,
            "事件数": len(事件集),
            "漏派": 漏派,
            "影子误标": 影子,
            "命中数": 命中数,
            "明细": 明细,
            "说明": "派发与窄前缀独占口径对齐，宽前缀未吞" if 对齐
                    else "存在漏派或影子误标（宽前缀吞窄嫌疑）",
        }
    finally:
        conn.close()
