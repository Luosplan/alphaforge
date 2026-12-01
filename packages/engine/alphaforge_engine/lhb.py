"""龙虎榜：资金净流向、流向板块、上榜个股与席位。

数据来自东财 datacenter，落在 `lhb` / `lhb_seat`。本模块只做聚合：
- 板块汇总按 `symbol.industry`，每只票只取 |净额| 最大的那条上榜原因
- 席位类型按名称启发式：机构专用 / 股通专用 / 游资名录 / 其余营业部
"""

from __future__ import annotations

import datetime as dt

from alphaforge_data import lhb_traders
from alphaforge_data.sources import eastmoney as em

from .market import MarketEngine


def _yi(value: float) -> float:
    return round(float(value or 0) / 1e8, 2)


def _unique_stocks(rows: list[dict]) -> list[dict]:
    """同一票多条原因时，板块汇总只保留 |净额| 最大的一条。"""
    best: dict[str, dict] = {}
    for r in rows:
        prev = best.get(r["code"])
        if prev is None or abs(r["net_amt"]) > abs(prev["net_amt"]):
            best[r["code"]] = r
    return list(best.values())


def _fetch(engine: MarketEngine, day: str) -> bool:
    """拉一日榜单并落库。有数据返回 True。"""
    if engine.repo.lhb_has(day):
        return True
    stocks = em.lhb_list(day)
    if not stocks:
        return False
    seats = em.lhb_seats(day)
    engine.repo.lhb_replace(day, stocks, seats)
    return True


def ensure(engine: MarketEngine, date: str | None = None) -> str | None:
    """保证指定日有榜单数据：库里没有就现拉现存。返回实际日期。

    未指定日期时按「今天 → 库内最新交易日 → 库内最新龙虎榜日」依次试，
    避免因子还停在上周五时，盘后已出的今日榜被挡住。
    """
    if date:
        day = date[:10]
        if _fetch(engine, day):
            return day
        known = engine.repo.lhb_dates(1)
        return known[0] if known else day

    today = dt.date.today().isoformat()
    trade = (engine.repo.trade_date() or "")[:10]
    known = engine.repo.lhb_dates(1)
    candidates: list[str] = []
    for d in (today, trade, known[0] if known else ""):
        if d and d not in candidates:
            candidates.append(d)
    for day in candidates:
        if _fetch(engine, day):
            return day
    return candidates[0] if candidates else None


def _merge_seats(seats: list[dict]) -> list[dict]:
    """多原因上榜时同一席位会重复出现，按席位名合并金额。"""
    bag: dict[str, dict] = {}
    for s in seats:
        key = s["seat_name"]
        cur = bag.get(key)
        if cur is None:
            bag[key] = {
                "seat_name": s["seat_name"],
                "seat_type": s["seat_type"],
                "buy_amt": s["buy_amt"],
                "sell_amt": s["sell_amt"],
                "net_amt": s["net_amt"],
                "reason": s["reason"],
            }
        else:
            cur["buy_amt"] += s["buy_amt"]
            cur["sell_amt"] += s["sell_amt"]
            cur["net_amt"] += s["net_amt"]
    return [lhb_traders.enrich_seat(s) for s in bag.values()]


def _seat_payload(s: dict) -> dict:
    return {
        "seat_name": s["seat_name"],
        "seat_type": s["seat_type"],
        "trader": s.get("trader"),
        "buy_amt": _yi(s["buy_amt"]),
        "sell_amt": _yi(s["sell_amt"]),
        "net_amt": _yi(s["net_amt"]),
        "reason": s["reason"],
    }


def _traders_by_code(seats: list[dict]) -> dict[str, list[str]]:
    """每只票当日出现过的知名游资（买/卖都算，去重保序）。"""
    bag: dict[str, list[str]] = {}
    seen: dict[str, set[str]] = {}
    for raw in seats:
        trader = lhb_traders.resolve(raw.get("seat_name") or "")
        code = raw.get("code")
        if not trader or not code:
            continue
        hit = seen.setdefault(code, set())
        if trader in hit:
            continue
        hit.add(trader)
        bag.setdefault(code, []).append(trader)
    return bag


def build(engine: MarketEngine, date: str | None = None) -> dict:
    day = ensure(engine, date)
    if not day:
        return {
            "date": None, "available": False,
            "summary": {}, "sectors": [], "stocks": [], "dates": [],
        }

    raw = engine.repo.lhb_stocks(day)
    seats = engine.repo.lhb_seats(day)
    umap = engine.repo.symbol_map()
    traders_map = _traders_by_code(seats)

    # 席位净额按类型汇总（命中名录的营业部计入游资）
    type_net = {"机构": 0.0, "北向": 0.0, "营业部": 0.0, "游资": 0.0}
    for raw_seat in seats:
        s = lhb_traders.enrich_seat(raw_seat)
        type_net[s["seat_type"]] = type_net.get(s["seat_type"], 0.0) + s["net_amt"]

    uniques = _unique_stocks(raw)
    buy_side = sum(r["net_amt"] for r in uniques if r["net_amt"] > 0)
    sell_side = sum(r["net_amt"] for r in uniques if r["net_amt"] < 0)

    # 板块：行业净流入 + 成分上榜股
    buckets: dict[str, dict] = {}
    for r in uniques:
        sym = umap.get(r["code"]) or {}
        ind = sym.get("industry") or "其他"
        b = buckets.setdefault(ind, {"name": ind, "net_amt": 0.0, "count": 0, "stocks": []})
        b["net_amt"] += r["net_amt"]
        b["count"] += 1
        b["stocks"].append({
            "code": r["code"],
            "name": r["name"] or sym.get("name") or r["code"],
            "net_amt": _yi(r["net_amt"]),
            "change_pct": r["change_pct"],
        })

    sectors = []
    for b in buckets.values():
        b["stocks"].sort(key=lambda x: abs(x["net_amt"]), reverse=True)
        sectors.append({
            "name": b["name"],
            "net_amt": _yi(b["net_amt"]),
            "count": b["count"],
            "stocks": b["stocks"][:5],
        })
    sectors.sort(key=lambda x: x["net_amt"], reverse=True)

    stocks = []
    for r in raw:
        sym = umap.get(r["code"]) or {}
        stocks.append({
            "code": r["code"],
            "name": r["name"] or sym.get("name") or r["code"],
            "industry": sym.get("industry") or "其他",
            "reason": r["reason"],
            "close": r["close"],
            "change_pct": r["change_pct"],
            "net_amt": _yi(r["net_amt"]),
            "buy_amt": _yi(r["buy_amt"]),
            "sell_amt": _yi(r["sell_amt"]),
            "deal_amt": _yi(r["deal_amt"]),
            "net_ratio": r["net_ratio"],
            "deal_ratio": r["deal_ratio"],
            "turnover": r["turnover"],
            "traders": traders_map.get(r["code"]) or [],
        })

    return {
        "date": day,
        "available": bool(raw),
        "dates": engine.repo.lhb_dates(30),
        "summary": {
            "count": len(uniques),
            "listings": len(raw),
            "net_buy": _yi(buy_side),
            "net_sell": _yi(sell_side),
            "net_total": _yi(buy_side + sell_side),
            "inst_net": _yi(type_net.get("机构", 0.0)),
            "north_net": _yi(type_net.get("北向", 0.0)),
            "hot_net": _yi(type_net.get("游资", 0.0)),
            "dept_net": _yi(type_net.get("营业部", 0.0)),
        },
        "sectors": sectors,
        "stocks": stocks,
    }


def stock_detail(engine: MarketEngine, code: str, date: str | None = None) -> dict:
    day = ensure(engine, date)
    if not day:
        return {"date": None, "code": code, "seats": [], "buy": [], "sell": []}
    seats = _merge_seats(engine.repo.lhb_seats(day, code))
    buy = sorted([s for s in seats if s["buy_amt"] > 0],
                 key=lambda s: s["buy_amt"], reverse=True)
    sell = sorted([s for s in seats if s["sell_amt"] > 0],
                  key=lambda s: s["sell_amt"], reverse=True)
    sym = engine.repo.symbol(code) or {}
    listings = [r for r in engine.repo.lhb_stocks(day) if r["code"] == code]
    return {
        "date": day,
        "code": code,
        "name": (listings[0]["name"] if listings else None) or sym.get("name") or code,
        "industry": sym.get("industry") or "其他",
        "listings": [
            {
                "reason": r["reason"],
                "change_pct": r["change_pct"],
                "net_amt": _yi(r["net_amt"]),
                "buy_amt": _yi(r["buy_amt"]),
                "sell_amt": _yi(r["sell_amt"]),
            }
            for r in listings
        ],
        "buy": [_seat_payload(s) for s in buy[:10]],
        "sell": [_seat_payload(s) for s in sell[:10]],
    }
