"""短线异动：拉升 / 跌停 / 快速大单。

发现路径按「板块 → 个股」，不再扫全 A：

1. **热门板块** —— 涨停池行业 + 当日行业涨幅/资金 + 炒作主线匹配概念
2. **成分股** —— 行业走本地库；概念走新浪 `node_top`（一页涨幅榜，百毫秒级）
3. **热门票 hq** —— 约 1s 差分，真正的秒级拉升
4. **跌停 / 大单** —— 跌停池；大单只对拉升候选取逐笔（约 8s）

全 A 56 页快照留给日频同步，不进异动热路径。
"""

from __future__ import annotations

import datetime as dt
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor

from alphaforge_core.market_session import is_live, label as session_label, session_state
from alphaforge_core.universe import pc

from . import hotspot

_BASE: deque[tuple[float, dict[str, dict]]] = deque(maxlen=2)
_LIVE: deque[tuple[float, dict[str, dict]]] = deque(maxlen=6)
_LOCK = threading.Lock()

_DISCOVER_GAP = 12.0
_LIVE_GAP = 1.0
_RESULT_TTL = 0.5
_LARGE_GAP = 8.0
_LIVE_UNIVERSE = 160

_last_discover = 0.0
_last_live = 0.0
_last_large = 0.0
_discovering = False
_live_busy = False
_cached: tuple[float, dict] | None = None
_large_cache: list[dict] = []
_watch: set[str] = set()
_hot_sectors: list[dict] = []  # UI 可见：本轮盯了哪些板块

_TICK_CANDIDATES = 8
_LARGE_AMT = 500_000.0
_SURGE_LIMIT = 40
_DOWN_LIMIT = 40


def _now() -> dt.datetime:
    return dt.datetime.now()


def _row_from_factor(it: dict, industry: str = "") -> dict:
    return {
        "code": it["code"],
        "name": it.get("name") or it["code"],
        "is_st": 0,
        "price": 0.0,
        "prev_close": 0.0,
        "change_pct": float(it.get("change_pct") or 0),
        "amount": float(it.get("amount") or 0) * 1e8,  # factor 是亿元
        "volume": 0.0,
        "turnover": 0.0,
        "industry": industry or it.get("industry") or "",
    }


def _match_concepts(repo, names: list[str], limit: int = 6) -> list[tuple[str, str]]:
    """题材名 → 概念板块 `(code, name)`。子串双向匹配。"""
    smap = repo.sector_map("concept")
    hits: list[tuple[str, str]] = []
    seen: set[str] = set()
    keys = [n.strip() for n in names if n and n.strip()]
    for code, name in smap.items():
        for key in keys:
            if key in name or name in key:
                if code not in seen:
                    seen.add(code)
                    hits.append((code, name))
                break
        if len(hits) >= limit:
            break
    return hits


def _seed_sectors(engine) -> tuple[list[str], list[tuple[str, str]], list[dict]]:
    """热门行业名、概念 `(code,name)`、涨停票。"""
    repo = engine.repo
    as_of = (
        engine.trade_date.isoformat()
        if getattr(engine, "trade_date", None)
        else _now().date().isoformat()
    )
    pool = hotspot._pool(engine, as_of)
    ups = pool.get("up") or []

    industries: list[str] = []
    seen_ind: set[str] = set()
    for r in ups:
        ind = (r.get("industry") or "").strip()
        if ind and ind not in seen_ind:
            seen_ind.add(ind)
            industries.append(ind)

    try:
        flows = repo.industry_flow(as_of) or []
    except Exception:  # noqa: BLE001
        flows = []
    for r in sorted(flows, key=lambda x: float(x.get("change_pct") or 0), reverse=True)[:10]:
        name = (r.get("name") or "").strip()
        if name and name not in seen_ind and name != "其他":
            seen_ind.add(name)
            industries.append(name)

    theme_names: list[str] = []
    try:
        lines = hotspot.lines(engine, limit=8)
        for it in lines.get("items") or []:
            theme_names.append(str(it.get("name") or ""))
            for leader in it.get("leaders") or []:
                # 龙头本身也进池
                pass
    except Exception:  # noqa: BLE001
        lines = {"items": []}

    concepts = _match_concepts(repo, theme_names, limit=6)
    # 主题匹配不到时：用涨停行业名再撞一遍概念
    if len(concepts) < 3:
        extra = _match_concepts(repo, industries[:8], limit=6)
        have = {c for c, _ in concepts}
        for c, n in extra:
            if c not in have:
                concepts.append((c, n))
            if len(concepts) >= 6:
                break

    return industries[:8], concepts[:6], ups


def _discover(engine, *, force: bool = False) -> None:
    """板块优先发现：行业成分（库）+ 概念涨幅榜（新浪一页）+ 涨停票。"""
    global _last_discover, _discovering, _hot_sectors
    with _LOCK:
        now = time.time()
        if _discovering:
            return
        if not force and _BASE and now - _last_discover < _DISCOVER_GAP:
            return
        _discovering = True

    try:
        from alphaforge_data.sources import sina

        industries, concepts, ups = _seed_sectors(engine)
        bag: dict[str, dict] = {}
        hot: list[dict] = []

        for ind in industries:
            try:
                pack = engine.repo.sector_stocks("industry", ind, limit=18)
            except Exception:  # noqa: BLE001
                continue
            n = 0
            for it in pack.get("items") or []:
                code = it.get("code")
                if not code or code in bag:
                    continue
                bag[code] = _row_from_factor(it, industry=ind)
                n += 1
            if n:
                hot.append({"kind": "industry", "key": ind, "name": ind, "count": n})

        def _fetch_concept(item: tuple[str, str]) -> tuple[str, str, list[dict]]:
            code, name = item
            try:
                rows = sina.node_top(code, limit=40)
            except Exception:  # noqa: BLE001
                rows = []
            return code, name, rows

        if concepts:
            with ThreadPoolExecutor(max_workers=min(6, len(concepts))) as pool:
                for code, name, rows in pool.map(_fetch_concept, concepts):
                    n = 0
                    for r in rows:
                        c = r.get("code")
                        if not c:
                            continue
                        r = dict(r)
                        r["industry"] = r.get("industry") or name
                        bag[c] = r
                        n += 1
                    if n:
                        hot.append({"kind": "concept", "key": code, "name": name, "count": n})

        for r in ups:
            code = r.get("code")
            if not code or code in bag:
                continue
            bag[code] = {
                "code": code,
                "name": r.get("name") or code,
                "is_st": 0,
                "price": float(r.get("price") or 0),
                "prev_close": 0.0,
                "change_pct": float(r.get("change_pct") or 0),
                "amount": float(r.get("amount") or 0),
                "volume": 0.0,
                "turnover": float(r.get("turnover") or 0),
                "industry": r.get("industry") or "",
            }

        with _LOCK:
            watch = list(_watch)
        for code in watch:
            bag.setdefault(code, {
                "code": code, "name": code, "is_st": 0, "price": 0.0,
                "prev_close": 0.0, "change_pct": 0.0, "amount": 0.0,
                "volume": 0.0, "turnover": 0.0, "industry": "",
            })

        if not bag:
            return
        with _LOCK:
            _BASE.append((time.time(), bag))
            _last_discover = time.time()
            _hot_sectors = hot
    finally:
        with _LOCK:
            _discovering = False


def _pick_universe(base: dict[str, dict]) -> list[str]:
    by_amt = sorted(base.values(), key=lambda r: float(r.get("amount") or 0), reverse=True)
    by_pct = sorted(
        (r for r in base.values() if abs(float(r.get("change_pct") or 0)) >= 2.5),
        key=lambda r: abs(float(r.get("change_pct") or 0)),
        reverse=True,
    )
    codes: list[str] = []
    seen: set[str] = set()
    for r in by_pct[:70] + by_amt[:90]:
        c = r.get("code")
        if c and c not in seen:
            seen.add(c)
            codes.append(c)
    with _LOCK:
        for c in _watch:
            if c not in seen:
                seen.add(c)
                codes.append(c)
    return codes[:_LIVE_UNIVERSE]


def _hq_to_row(code: str, q: dict, base: dict | None) -> dict:
    base = base or {}
    return {
        "code": code,
        "name": base.get("name") or q.get("name") or code,
        "is_st": base.get("is_st") or 0,
        "price": float(q.get("price") or 0),
        "prev_close": float(q.get("prev_close") or base.get("prev_close") or 0),
        "change_pct": float(q.get("change_pct") or 0),
        "amount": float(q.get("amount") or 0),
        "volume": float(q.get("volume") or 0),
        "turnover": float(base.get("turnover") or 0),
        "industry": base.get("industry") or "",
        "high": float(q.get("high") or 0),
        "low": float(q.get("low") or 0),
        "open": float(q.get("open") or 0),
    }


def _refine_live(*, force: bool = False) -> None:
    global _last_live, _live_busy
    with _LOCK:
        now = time.time()
        if _live_busy:
            return
        if not force and _LIVE and now - _last_live < _LIVE_GAP:
            return
        base = _BASE[-1][1] if _BASE else {}
        if not base:
            return
        _live_busy = True
        universe = _pick_universe(base)

    try:
        from alphaforge_data.sources import sina
        quotes = sina.realtime(universe)
        bag: dict[str, dict] = {}
        for code in universe:
            q = quotes.get(code)
            if not q:
                continue
            bag[code] = _hq_to_row(code, q, base.get(code))
        if not bag:
            return
        with _LOCK:
            _LIVE.append((time.time(), bag))
            _last_live = time.time()
    finally:
        with _LOCK:
            _live_busy = False


def _live_frames() -> list[tuple[float, dict[str, dict]]]:
    with _LOCK:
        return list(_LIVE)


def _base_frames() -> list[tuple[float, dict[str, dict]]]:
    with _LOCK:
        return list(_BASE)


def _surge_items(
    frames: list[tuple[float, dict[str, dict]]],
    umap: dict,
    *,
    window: float,
) -> list[dict]:
    if not frames:
        return []
    cur_ts, cur = frames[-1]
    if len(frames) >= 2:
        prev_ts, prev = frames[-2]
        elapsed = max(cur_ts - prev_ts, 0.4)
    else:
        prev, elapsed = {}, window

    out: list[dict] = []
    for code, row in cur.items():
        pct = float(row.get("change_pct") or 0)
        price = float(row.get("price") or 0)
        amount = float(row.get("amount") or 0)
        if price <= 0:
            continue
        is_st = bool(row.get("is_st"))
        limit = pc(code, is_st) * 100
        if pct >= limit - 0.15:
            continue

        prev_row = prev.get(code) or {}
        prev_pct = float(prev_row.get("change_pct") or pct)
        prev_amt = float(prev_row.get("amount") or amount)
        d_pct = pct - prev_pct
        d_amt = max(0.0, amount - prev_amt)
        if not prev_row:
            d_pct = max(0.0, pct - 4.0) * 0.25
            d_amt = amount * 0.015

        pace = d_pct / elapsed
        if pace < 0.12 and not (pace >= 0.06 and d_amt >= 4e5):
            if d_pct < 0.25 and not (d_pct >= 0.15 and d_amt >= 8e5):
                continue

        sym = umap.get(code) or {}
        score = pace * 50 + min(d_amt / 1e7, 8) * 3 + max(pct, 0) * 0.25
        industry = row.get("industry") or sym.get("industry") or ""
        out.append({
            "code": code,
            "name": row.get("name") or sym.get("name") or code,
            "kind": "surge",
            "title": "异动拉升",
            "price": round(price, 2),
            "change_pct": round(pct, 2),
            "delta_pct": round(d_pct, 2),
            "amount": round(amount / 1e8, 2),
            "delta_amount": round(d_amt / 1e8, 3),
            "turnover": round(float(row.get("turnover") or 0), 2),
            "industry": industry,
            "score": round(score, 1),
            "detail": f"{elapsed:.1f}s 涨幅 +{d_pct:.2f}% · 额 +{d_amt / 1e4:.0f} 万"
                      + (f" · {industry}" if industry else ""),
            "approx": False,
        })

    out.sort(key=lambda x: (-x["score"], -x["delta_pct"]))
    return out[:_SURGE_LIMIT]


def _limit_down_items(engine, umap: dict) -> list[dict]:
    as_of = (
        engine.trade_date.isoformat()
        if getattr(engine, "trade_date", None)
        else _now().date().isoformat()
    )
    pool = hotspot._pool(engine, as_of)
    rows = pool.get("down") or []
    out: list[dict] = []
    for r in rows:
        code = r.get("code") or ""
        if not code:
            continue
        sym = umap.get(code) or {}
        amt = float(r.get("amount") or 0)
        seal = float(r.get("seal_fund") or 0)
        out.append({
            "code": code,
            "name": r.get("name") or sym.get("name") or code,
            "kind": "limit_down",
            "title": "跌停",
            "price": round(float(r.get("price") or 0), 2),
            "change_pct": round(float(r.get("change_pct") or 0), 2),
            "delta_pct": round(float(r.get("change_pct") or 0), 2),
            "amount": round(amt / 1e8, 2),
            "delta_amount": 0.0,
            "turnover": round(float(r.get("turnover") or 0), 2),
            "industry": r.get("industry") or sym.get("industry") or "",
            "score": round(abs(float(r.get("change_pct") or 0)) + min(seal / 1e8, 5), 1),
            "detail": (
                f"末封 {str(r.get('last_seal') or '')[:5] or '—'}"
                f" · 封单 {seal / 1e8:.2f} 亿"
                if seal else f"跌停 · 额 {amt / 1e8:.2f} 亿"
            ),
            "approx": False,
        })
    out.sort(key=lambda x: (x["change_pct"], -x["amount"]))
    return out[:_DOWN_LIMIT]


def _large_buy_items(surge: list[dict], umap: dict) -> list[dict]:
    from alphaforge_data.sources import eastmoney as em

    out: list[dict] = []
    for row in surge[:_TICK_CANDIDATES]:
        code = row["code"]
        pack = em.ticks(code, limit=60)
        items = pack.get("items") or []
        if not items:
            continue
        buys = [t for t in items if t.get("side") == "buy" and float(t.get("amount") or 0) >= _LARGE_AMT]
        sells = [t for t in items if t.get("side") == "sell" and float(t.get("amount") or 0) >= _LARGE_AMT]
        buy_amt = sum(float(t["amount"]) for t in buys)
        sell_amt = sum(float(t["amount"]) for t in sells)
        if buy_amt < _LARGE_AMT * 2:
            continue
        if buy_amt < sell_amt * 1.2 and len(buys) < 3:
            continue
        prices = [float(t["price"]) for t in items if t.get("price")]
        lifting = bool(prices) and prices[-1] >= prices[0] * 1.002
        if not lifting and row.get("delta_pct", 0) < 0.2:
            continue

        sym = umap.get(code) or {}
        score = (buy_amt - sell_amt) / 1e8 * 10 + len(buys) * 1.5 + float(row.get("delta_pct") or 0) * 8
        out.append({
            "code": code,
            "name": row.get("name") or sym.get("name") or code,
            "kind": "large_buy",
            "title": "快速大单",
            "price": row.get("price") or 0,
            "change_pct": row.get("change_pct") or 0,
            "delta_pct": row.get("delta_pct") or 0,
            "amount": row.get("amount") or 0,
            "delta_amount": round((buy_amt - sell_amt) / 1e8, 3),
            "turnover": row.get("turnover") or 0,
            "industry": row.get("industry") or sym.get("industry") or "",
            "score": round(score, 1),
            "detail": (
                f"买盘大单 {buy_amt / 1e4:.0f} 万 / {len(buys)} 笔"
                f" · 卖盘 {sell_amt / 1e4:.0f} 万"
            ),
            "approx": True,
        })
    out.sort(key=lambda x: -x["score"])
    return out


def build(engine, kind: str = "all", *, force: bool = False) -> dict:
    """返回短线异动列表。`kind`: all / surge / limit_down / large_buy"""
    global _cached, _last_large, _large_cache, _watch
    now = time.time()
    if not force and _cached and now - _cached[0] < _RESULT_TTL:
        payload = dict(_cached[1])
        if kind != "all":
            payload["items"] = [x for x in payload.get("items") or [] if x.get("kind") == kind]
        return payload

    umap = engine.repo.symbol_map() if hasattr(engine, "repo") else {}
    state = session_state(_now(), _now().date().isoformat())
    live = is_live(state)

    if live or force or not _BASE:
        try:
            _discover(engine, force=force or not _BASE)
        except Exception:  # noqa: BLE001
            pass

    if live or force:
        try:
            _refine_live(force=force)
        except Exception:  # noqa: BLE001
            pass

    live_frames = _live_frames()
    base_frames = _base_frames()
    if len(live_frames) >= 2:
        surge = _surge_items(live_frames, umap, window=_LIVE_GAP)
        as_src = live_frames
        poll = _LIVE_GAP
    elif live_frames:
        # 只有一拍 hq：先用绝对涨幅弱信号，别空等
        surge = _surge_items(live_frames, umap, window=_LIVE_GAP)
        as_src = live_frames
        poll = _LIVE_GAP
    else:
        surge, as_src, poll = [], base_frames, _DISCOVER_GAP

    downs = _limit_down_items(engine, umap)

    if live and surge and (force or now - _last_large >= _LARGE_GAP):
        try:
            _large_cache = _large_buy_items(surge, umap)
            _last_large = time.time()
        except Exception:  # noqa: BLE001
            pass
    larges = list(_large_cache) if live else []

    with _LOCK:
        _watch = {x["code"] for x in surge[:30]} | {x["code"] for x in larges[:10]}
        sectors = list(_hot_sectors)

    items = surge + larges + downs
    rank = {"large_buy": 0, "surge": 1, "limit_down": 2}
    items.sort(key=lambda x: (rank.get(x["kind"], 9), -x["score"]))

    as_of = (
        dt.datetime.fromtimestamp(as_src[-1][0]).strftime("%H:%M:%S")
        if as_src else None
    )
    payload = {
        "as_of": as_of,
        "session": state,
        "session_label": session_label(state),
        "live": live,
        "scan_gap": poll,
        "discover_gap": _DISCOVER_GAP,
        "sectors": sectors,
        "available": bool(items) or bool(as_src),
        "summary": {
            "surge": len(surge),
            "large_buy": len(larges),
            "limit_down": len(downs),
            "total": len(items),
        },
        "items": items,
    }
    _cached = (time.time(), payload)

    if kind != "all":
        out = dict(payload)
        out["items"] = [x for x in items if x.get("kind") == kind]
        return out
    return payload
