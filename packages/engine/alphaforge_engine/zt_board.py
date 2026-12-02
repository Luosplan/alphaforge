"""每日涨停榜：按连板数分层。

热点页要的是「题材叙事 + 龙头摘要」；这里要的是「今天全部涨停、按板数拆开」。
数据同源（东财涨停池，失败退回本地因子表），缓存也共用 `hotspot._pool`，
不要再打一遍上游。
"""

from __future__ import annotations

from alphaforge_core.universe import board_of, exchange_of

from . import hotspot
from .profile import board_full, board_tag


def _fmt_row(row: dict, *, local: bool = False) -> dict:
    boards = int(row.get("boards") or 1)
    amount = float(row.get("amount") or 0)
    # 上游是元；本地因子表兜底时已经是亿元 × 1e8（见 hotspot._leaders_local）
    amount_yi = round(amount / 1e8, 2)
    seal = float(row.get("seal_fund") or 0)
    code = row.get("code") or ""
    board = board_of(code)
    exchange = exchange_of(code)
    return {
        "code": code,
        "name": row.get("name") or "",
        "board_tag": board_tag(code, board, exchange),
        "board_name": board_full(code, board, exchange),
        "price": round(float(row.get("price") or 0), 2),
        "change_pct": round(float(row.get("change_pct") or 0), 2),
        "amount": amount_yi,
        "float_mv": round(float(row.get("float_mv") or 0), 2),
        "turnover": round(float(row.get("turnover") or 0), 2),
        "boards": boards,
        "boards_label": "首板" if boards <= 1 else f"{boards} 连板",
        "first_seal": row.get("first_seal") or "",
        "last_seal": row.get("last_seal") or "",
        "seal_fund": round(seal / 1e8, 2) if not local else round(seal / 1e8, 2),
        "broken": int(row.get("broken") or 0),
        "industry": row.get("industry") or "",
        "stat_days": int(row.get("stat_days") or 0),
        "stat_count": int(row.get("stat_count") or 0),
        "score": round(hotspot._leader_score(row), 1),
    }


def _from_local(engine, date: str) -> list[dict]:
    """上游空时：因子表涨停名单 + 日线回溯连板数。"""
    repo = engine.repo
    # 优先读库里的 limit_cnt，免去逐票回溯
    try:
        rows = repo.conn.execute(
            "SELECT f.code, s.name, f.change_pct, f.amount, f.industry, f.float_mv, "
            "f.limit_cnt, f.price, COALESCE(f.seal_hold, 0), COALESCE(f.open_pct, 0) "
            "FROM factor f JOIN symbol s ON s.code = f.code "
            "WHERE f.trade_date = ? AND f.limit_up = 1",
            (date,),
        ).fetchall()
    except Exception:  # noqa: BLE001 — 老库可能还没 seal_hold / open_pct
        rows = repo.conn.execute(
            "SELECT f.code, s.name, f.change_pct, f.amount, f.industry, f.float_mv, "
            "f.limit_cnt, f.price, 0, 0 "
            "FROM factor f JOIN symbol s ON s.code = f.code "
            "WHERE f.trade_date = ? AND f.limit_up = 1",
            (date,),
        ).fetchall()
    out: list[dict] = []
    for code, name, pct, amount, industry, fmv, lcnt, price, seal_hold, open_pct in rows:
        boards = int(float(lcnt or 0)) or hotspot._local_boards(repo.conn, code, date) or 1
        raw = {
            "code": code,
            "name": name,
            "price": float(price or 0),
            "change_pct": float(pct or 0),
            "amount": float(amount or 0) * 1e8,
            "float_mv": float(fmv or 0),
            "turnover": 0.0,
            "boards": boards,
            "first_seal": "",
            "last_seal": "",
            "seal_fund": 0.0,
            "broken": 0,
            "industry": industry or "",
            "stat_days": 0,
            "stat_count": 0,
            # 本地没有封单时，用未开板 + 开盘涨幅稍微拉开分差，避免全同分
            "_local_boost": float(seal_hold or 0) * 12 + min(float(open_pct or 0), 10) * 0.4,
        }
        item = _fmt_row(raw, local=True)
        item["score"] = round(item["score"] + raw["_local_boost"], 1)
        out.append(item)
    return out


def _default_date(engine) -> str | None:
    """缺省看哪一天。盘中是今天，收盘后是库内最新交易日。

    东财涨停池盘中就返回当日已封的票（2026-12-02 上午 10 点 45 只），而
    `engine.trade_date` 还停在上一个交易日——两者混用就是「页面写着 12-01
    收盘、实际今天已经 45 家涨停」。
    """
    import datetime as dt

    from alphaforge_core.market_session import is_live, session_state

    today = dt.date.today()
    if is_live(session_state(dt.datetime.now(), today.isoformat())):
        return today.isoformat()
    return engine.trade_date.isoformat() if engine.trade_date else None


def build(engine, date: str | None = None) -> dict:
    """每日涨停按板数分层。

    `tiers` 从高板到首板排：先看高度，再看同板内龙头分。
    """
    as_of = (date or "").strip() or _default_date(engine)
    if not as_of:
        return {
            "date": None, "available": False, "local": False,
            "total": 0, "max_boards": 0, "summary": [], "tiers": [], "items": [],
        }

    pool = hotspot._pool(engine, as_of)
    local = False
    raw_rows = pool.get("up") or []
    if raw_rows:
        items = [_fmt_row(r) for r in raw_rows]
    else:
        items = _from_local(engine, as_of)
        local = bool(items)

    by: dict[int, list[dict]] = {}
    for row in items:
        by.setdefault(int(row["boards"] or 1), []).append(row)

    tiers: list[dict] = []
    for boards in sorted(by.keys(), reverse=True):
        group = sorted(
            by[boards],
            key=lambda r: (-r["score"], r["first_seal"] or "99:99", -r["amount"]),
        )
        label = "首板" if boards <= 1 else f"{boards} 连板"
        tiers.append({
            "boards": boards,
            "label": label,
            "count": len(group),
            "items": group,
        })

    flat = [row for t in tiers for row in t["items"]]
    return {
        "date": as_of,
        "available": bool(flat),
        "local": local,
        "total": len(flat),
        "max_boards": max((t["boards"] for t in tiers), default=0),
        "down_total": len(pool.get("down") or []) if not local else 0,
        "summary": [
            {"boards": t["boards"], "label": t["label"], "count": t["count"]}
            for t in tiers
        ],
        "tiers": tiers,
        "items": flat,
    }
