"""订阅：主题前缀订阅的保存与前缀树版本账册。

前缀工程形态（存订之前择定）：当时的前缀树收进审计账册且把拒回刷。
- 每次存/退订阅，把当时的整棵前缀树快照写进 前缀树账册（审计账册），账册编号即树版本。
- 存订须带 基版本；基版本落后于账册当前版本 → 版本冲突，拒回刷（请刷新后重试），
  两名同时改订阅不会互相覆盖前缀树。
- 隔离此侧读引用不同：匹配器与对账只读本侧账册快照/当前版本，不认请求自带的树。
备选形态（配错前缀划入只读归档 + 匹配器改绑读集合 + 宽窄双写两轨）未采用：
它隔离的是派发侧读集，管不到存订瞬间的互相覆盖，正是争用失败测要堵的口。
"""
from __future__ import annotations
import json
import uuid
from app.db import 连接
from app.services import 校验
from app.services.时间 import 此刻


class 版本冲突(Exception):
    """基版本落后于前缀树账册当前版本：拒回刷。"""


def 规范化前缀(前缀) -> str:
    前缀 = 校验.非空("主题前缀", 前缀)
    段 = [s.strip() for s in 前缀.split(".")]
    段 = [s for s in 段 if s]
    if not 段:
        raise ValueError("主题前缀不能为空段")
    return ".".join(段)


def _版本(conn) -> int:
    return int(conn.execute(
        "SELECT 版本 FROM 前缀树版本 WHERE 键='当前'").fetchone()["版本"])


def _占位升级(conn, 基版本: int) -> int:
    """原子比较并交换占住新版本：并发下只有一人成功，败者拒回刷。"""
    cur = conn.execute(
        "UPDATE 前缀树版本 SET 版本=版本+1 WHERE 键='当前' AND 版本=?", (基版本,))
    if cur.rowcount != 1:
        raise 版本冲突(f"前缀树已变更（你基于v{基版本}），拒回刷：请刷新后重试")
    return 基版本 + 1


def 当前版本() -> int:
    conn = 连接()
    try:
        return _版本(conn)
    finally:
        conn.close()


def _快照(conn) -> list:
    return [dict(r) for r in conn.execute(
        "SELECT 订阅号,端点键,主题前缀 FROM 订阅 WHERE 启用=1 ORDER BY 主题前缀"
    ).fetchall()]


def 存订阅(body: dict) -> dict:
    端点键 = 校验.非空("端点键", body.get("端点键"))
    前缀 = 规范化前缀(body.get("主题前缀"))
    if body.get("基版本") is None or str(body.get("基版本")).strip() == "":
        raise ValueError("缺少基版本：先读订阅列表拿到当前前缀树版本再保存")
    基版本 = int(body.get("基版本"))
    订阅号 = str(body.get("订阅号") or f"SUB-{uuid.uuid4().hex[:10]}")
    t = 此刻()
    conn = 连接()
    try:
        新版 = _占位升级(conn, 基版本)
        if not conn.execute("SELECT 1 FROM 投递端点 WHERE 端点键=?", (端点键,)).fetchone():
            raise ValueError("端点不存在")
        if conn.execute(
            "SELECT 1 FROM 订阅 WHERE 端点键=? AND 主题前缀=?", (端点键, 前缀)
        ).fetchone():
            raise ValueError("该端点已订此主题前缀")
        conn.execute(
            "INSERT INTO 订阅(订阅号,端点键,主题前缀,启用,创建时,更新时) VALUES (?,?,?,1,?,?)",
            (订阅号, 端点键, 前缀, t, t),
        )
        快照 = _快照(conn)
        conn.execute(
            "INSERT INTO 前缀树账册(时刻,操作,订阅号,版本快照,详情) VALUES (?,?,?,?,?)",
            (t, "存订阅", 订阅号, json.dumps(快照, ensure_ascii=False), f"{端点键} 订 {前缀}"),
        )
        conn.commit()
        return {"订阅号": 订阅号, "端点键": 端点键, "主题前缀": 前缀, "版本": 新版, "快照": 快照}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def 退订(订阅号: str, 基版本: int) -> dict:
    订阅号 = 校验.非空("订阅号", 订阅号)
    t = 此刻()
    conn = 连接()
    try:
        新版 = _占位升级(conn, int(基版本))
        row = conn.execute("SELECT * FROM 订阅 WHERE 订阅号=?", (订阅号,)).fetchone()
        if not row:
            raise ValueError("无此订阅")
        conn.execute("DELETE FROM 订阅 WHERE 订阅号=?", (订阅号,))
        快照 = _快照(conn)
        conn.execute(
            "INSERT INTO 前缀树账册(时刻,操作,订阅号,版本快照,详情) VALUES (?,?,?,?,?)",
            (t, "退订", 订阅号, json.dumps(快照, ensure_ascii=False),
             f"退 {row['端点键']} 的 {row['主题前缀']}"),
        )
        conn.commit()
        return {"订阅号": 订阅号, "版本": 新版, "快照": 快照}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def 订阅列表() -> dict:
    conn = 连接()
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM 订阅 ORDER BY 主题前缀,端点键").fetchall()]
        命中 = {r["订阅号"]: int(r["c"]) for r in conn.execute(
            "SELECT 订阅号, COUNT(*) AS c FROM 派发流水 GROUP BY 订阅号").fetchall()}
        for r in rows:
            r["命中数"] = 命中.get(r["订阅号"], 0)
        return {"版本": _版本(conn), "订阅": rows}
    finally:
        conn.close()


def 账册列表() -> list:
    conn = 连接()
    try:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM 前缀树账册 ORDER BY 编号 DESC LIMIT 50").fetchall()]
    finally:
        conn.close()
