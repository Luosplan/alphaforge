"""短线异动：拉升 / 跌停 / 快速大单。

发现路径改成「全市场网格 → 个股」，与最初的「板块 → 个股」相反：

1. **全市场网格** —— 每股 15s 一次全 A 实时报价（`sina.realtime` 按 800 分块，
   7 个请求约 2s）。它同时解决两件事：今天谁在涨（选盯盘池）、谁刚跳了一下
   （15s 粒度的 Δ）。
2. **盯盘池** —— 网格里涨幅前 130 + 成交额前 90 + 今日涨停 + 自选，取 1s 差分，
   这才是秒级的「突然拉升」。
3. **多窗口判定** —— 1s / 30s / 60s / 120s 四个窗口同时看。只比相邻两帧（1s）
   的话，三分钟匀速拉 5% 这种最典型的快速拉升永远触发不了。
4. **后台常驻** —— 扫描跑在自己的线程里，不依赖前端是否打开异动页；命中的
   事件进环形缓冲，页面打开时能回看「刚才拉了什么」。

为什么不再按板块发现：板块榜只有东财 `push2` 给，那个接口 8 连就整机拉黑，
按板块拉完成股再差分是不可持续的；而全市场网格本身就是全覆盖，选出来的
池子只会比「几个热门板块的成分股」更全。
"""

from __future__ import annotations

import datetime as dt
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor

from alphaforge_core.market_session import is_live, label as session_label, session_state
from alphaforge_core.universe import board_of, exchange_of, pc

from . import hotspot, livegrid
from .profile import board_full, board_tag

_LIVE_GAP = 1.0          # 个股 hq 差分间隔
_GRID_GAP = livegrid.GAP  # 全市场网格间隔
_RESULT_TTL = 0.5
_LARGE_GAP = 20.0        # 逐笔大单：推 push2，间隔必须放宽
_LIVE_UNIVERSE = 240
_LIVE_HISTORY = 360      # 1s 一帧 × 360 = 6 分钟，够算 120s 累计涨幅

_WINDOWS = (1, 30, 60, 120)
# 各窗口的最小涨幅（%）与最小成交额增量（元）。150s 拉 3% 才是「快速拉升」，
# 原来按 0.12%/s 折算等于 7.2%/分钟，只有一秒跳水的票能命中。
_MOVE = {1: 0.35, 30: 1.0, 60: 1.5, 120: 2.2}
_MIN_AMT = {1: 3e5, 30: 5e5, 60: 8e5, 120: 1e6}

_LIVE: deque[tuple[float, dict[str, dict]]] = deque(maxlen=_LIVE_HISTORY)
_EVENTS: deque[dict] = deque(maxlen=400)
_LOCK = threading.Lock()

_last_live = 0.0
_last_large = 0.0
_live_busy = False
_cached: tuple[float, dict] | None = None
_large_cache: list[dict] = []
_hot_sectors: list[dict] = []
_scanner: threading.Thread | None = None
_scan_stat = {"ticks": 0, "events": 0, "error": ""}

_TICK_CANDIDATES = 4
_LARGE_AMT = 500_000.0
_SURGE_LIMIT = 40
_DOWN_LIMIT = 40


def _now() -> dt.datetime:
    return dt.datetime.now()


def _grid_rows() -> dict[str, dict]:
    return livegrid.rows()


def _pick_universe(grid: dict[str, dict]) -> list[str]:
    """盯盘池：今天涨得最多的 + 成交额最大的，各取一段。

    只按涨幅取会漏掉「大票刚启动」（涨幅还没进前列但成交额已经是全场第一），
    只按成交额取又会漏掉小票的暴力拉升。两个维度都取一段，去重后封顶。
    """
    by_pct = sorted(grid.values(), key=lambda r: float(r.get("change_pct") or 0),
                    reverse=True)
    by_amt = sorted(grid.values(), key=lambda r: float(r.get("amount") or 0),
                    reverse=True)
    codes: list[str] = []
    seen: set[str] = set()
    for r in by_pct[:130] + by_amt[:90]:
        c = r.get("code")
        if c and c not in seen:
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
        grid = livegrid.rows()
        if not grid:
            return
        _live_busy = True
        universe = _pick_universe(grid)

    try:
        from alphaforge_data.sources import sina

        quotes = sina.realtime(universe, chunk=120)
        bag: dict[str, dict] = {}
        for code in universe:
            q = quotes.get(code)
            if not q:
                continue
            bag[code] = _hq_to_row(code, q, grid.get(code))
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


def _frame_before(frames: list[tuple[float, dict[str, dict]]],
                  seconds: float) -> tuple[float, dict[str, dict]] | None:
    """取 `seconds` 秒之前最接近的一帧。没有就返回 None，由调用方跳过该窗口。"""
    if not frames:
        return None
    pivot = frames[-1][0] - seconds
    pick = None
    for ts, bag in frames:
        if ts <= pivot:
            pick = (ts, bag)
        else:
            break
    return pick


def _surge_items(frames: list[tuple[float, dict[str, dict]]],
                 umap: dict) -> list[dict]:
    """多窗口拉升判定：1s / 30s / 60s / 120s。

    只比相邻两帧（1s）是不够的。一只票三分钟匀速拉 5%，每一帧只涨
    0.028%，按「每秒涨幅」算永远达不到阈值——而这就是盘中最常见的
    快速拉升形态。反过来，四个窗口都按各自的阈值判，再用「每分钟涨幅」
    归一（越短窗口的单位时间强度越高），取最强的那一档作为结论。
    """
    if len(frames) < 2:
        return []
    cur_ts, cur = frames[-1]
    refs: dict[int, dict[str, dict]] = {}
    for w in _WINDOWS:
        hit = _frame_before(frames, w)
        if hit:
            refs[w] = hit[1]
    if not refs:
        return []

    out: list[dict] = []
    for code, row in cur.items():
        price = float(row.get("price") or 0)
        pct = float(row.get("change_pct") or 0)
        if price <= 0:
            continue
        # 已经封板的不算「正在拉升」，那是结果不是过程
        if pct >= pc(code, bool(row.get("is_st"))) * 100 - 0.15:
            continue

        best: tuple[float, int, float, float] | None = None
        for w, ref in refs.items():
            prev = ref.get(code)
            if not prev:
                continue
            d_pct = pct - float(prev.get("change_pct") or 0)
            d_amt = max(0.0, float(row.get("amount") or 0)
                        - float(prev.get("amount") or 0))
            # 成交额门槛取「绝对值」与「该票自身成交额的一个比例」的大者：
            # 只看绝对值会漏掉小票的快速拉升，只看比例又会让几十万成交的
            # 僵尸股靠一次挂单跳价混进来。
            if d_pct < _MOVE[w] or d_amt < max(_MIN_AMT[w],
                                               float(row.get("amount") or 0) * 0.003):
                continue
            intensity = d_pct / w * 60
            if best is None or intensity > best[0]:
                best = (intensity, w, d_pct, d_amt)
        if best is None:
            continue

        intensity, w, d_pct, d_amt = best
        sym = umap.get(code) or {}
        score = intensity * 12 + min(d_amt / 1e7, 8) * 3 + max(pct, 0) * 0.25
        industry = row.get("industry") or sym.get("industry") or ""
        out.append({
            "code": code,
            "name": row.get("name") or sym.get("name") or code,
            "kind": "surge",
            "title": "异动拉升",
            "price": round(price, 2),
            "change_pct": round(pct, 2),
            "delta_pct": round(d_pct, 2),
            "window": w,
            "amount": round(float(row.get("amount") or 0) / 1e8, 2),
            "delta_amount": round(d_amt / 1e8, 3),
            "turnover": round(float(row.get("turnover") or 0), 2),
            "industry": industry,
            "score": round(score, 1),
            "detail": f"{w}s 内 +{d_pct:.2f}% · 额 +{d_amt / 1e4:.0f} 万"
                      + (f" · {industry}" if industry else ""),
            "approx": False,
        })

    out.sort(key=lambda x: (-x["score"], -x["delta_pct"]))
    return out[:_SURGE_LIMIT]


def _grid_limit_down(umap: dict) -> list[dict]:
    """盘中跌停池：东财那个池子盘中恒返回空（实测今日 45 涨停 / 0 跌停，
    昨天的才有 16 只），所以按「实时价 == 昨收 ×(1−幅度)」从网格自算。
    幅度与热点页共用 `hotspot.limit_band`，两个页面才不会报出不同家数。
    """
    out: list[dict] = []
    for row in livegrid.rows().values():
        sym = umap.get(row["code"]) or {}
        name = row.get("name") or sym.get("name") or ""
        prev = float(row.get("prev_close") or 0)
        price = float(row.get("price") or 0)
        if prev <= 0 or price <= 0:
            continue
        floor = round(prev * (1 - hotspot.limit_band(row["code"], name)), 2)
        # 用「等于」而不是「小于」：跌停价必然正好等于 round(昨收×(1−幅度),2)。
        # 价格比算出来的跌停价还低，说明幅度假设错了（库里 ST 标记过期，
        # 实际是 10% 的票被当成 5%），这种票宁可不算，也不能当成跌停报出去。
        if abs(price - floor) > 0.011:
            continue
        out.append({
            "code": row["code"], "name": name,
            "price": price, "change_pct": float(row.get("change_pct") or 0),
            "amount": float(row.get("amount") or 0), "turnover": 0.0,
            "industry": row.get("industry") or sym.get("industry") or "",
            "seal_fund": 0.0, "last_seal": "",
        })
    return out


def _limit_down_items(engine, umap: dict) -> list[dict]:
    # 跌停池必须用今天：库里此刻还是上一个交易日，拿昨天的算等于把昨天的
    # 封单当成此刻的。收盘后上游才有当日池子，盘中只能靠网格自算。
    now = _now()
    as_of = now.date().isoformat()
    if is_live(session_state(now, as_of)):
        rows = _grid_limit_down(umap)
    else:
        rows = hotspot._pool(engine, as_of).get("down") or []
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


def _record(surge: list[dict]) -> None:
    """把命中的拉升写进流水。同一只票 3 分钟内只记一条，避免刷屏。

    流水是「用户离开页面也能回看」的载体：扫描线程 9:30 就开始跑，页面
    10:20 打开时看到的空表格只是因为此刻没有异动，不代表今天没异动过。
    """
    if not surge:
        return
    seen = {(e["code"], e["window"]) for e in _EVENTS
            if time.time() - e["ts"] < 180}
    for row in surge:
        if (row["code"], row["window"]) in seen:
            continue
        _EVENTS.appendleft({**row, "ts": time.time(),
                            "at": _now().strftime("%H:%M:%S")})
        _scan_stat["events"] += 1


def _hot_by_industry(grid: dict[str, dict], limit: int = 8) -> list[dict]:
    """盯盘池覆盖到的热门行业，只用于页面提示「这一轮在盯什么」。"""
    agg: dict[str, list[float]] = {}
    for row in grid.values():
        ind = row.get("industry") or ""
        pct = float(row.get("change_pct") or 0)
        if not ind or pct < 3:
            continue
        agg.setdefault(ind, []).append(pct)
    rows = [{"kind": "industry", "key": name, "name": name,
             "count": len(v), "change_pct": round(sum(v) / len(v), 2)}
            for name, v in agg.items()]
    rows.sort(key=lambda r: (-r["count"], -r["change_pct"]))
    return rows[:limit]


def _scan_tick(*, force: bool = False) -> dict:
    """跑一轮扫描。纯网络 + 内存，不碰数据库——它要在自己的线程里裸跑。"""
    global _last_large, _hot_sectors
    now = time.time()
    livegrid.refresh(force=force)
    grid = _grid_rows()
    if not grid:
        return {"surge": [], "large": []}

    _refine_live(force=force)
    surge = _surge_items(_live_frames(), {})
    _record(surge)
    with _LOCK:
        _hot_sectors = _hot_by_industry(grid)
    _scan_stat["ticks"] += 1

    large: list[dict] = []
    if surge and (force or now - _last_large >= _LARGE_GAP):
        large = _large_buy_items(surge, {})
        _last_large = time.time()
    return {"surge": surge, "large": large}


def _scanner_loop() -> None:
    """常驻扫描：盘中每秒一帧，收盘/午休只睡。

    为什么放在引擎里而不是 FastAPI 的后台任务：它只依赖行情源和自己的内存
    状态，拿到 codes 之后与 web 层没有任何耦合，换 CLI 跑也一样。
    """
    global _large_cache
    while True:
        try:
            state = session_state(_now(), _now().date().isoformat())
            if is_live(state):
                out = _scan_tick()
                if out["large"]:
                    with _LOCK:
                        _large_cache = out["large"]
            _scan_stat["error"] = ""
        except Exception as exc:                              # noqa: BLE001
            _scan_stat["error"] = f"{type(exc).__name__}: {exc}"
        time.sleep(_LIVE_GAP)


def start_scanner(codes: list[str], industries: dict[str, str]) -> bool:
    """启动常驻扫描。`codes` / `industries` 由调用方从库里取一次。

    网格线程在 `livegrid` 里独立跑，这里只负责秒级差分与流水记录。
    """
    global _scanner
    livegrid.start(codes, industries)
    if _scanner and _scanner.is_alive():
        return False
    _scanner = threading.Thread(target=_scanner_loop, name="anomaly-scan",
                                daemon=True)
    _scanner.start()
    return True


def build(engine, kind: str = "all", *, force: bool = False) -> dict:
    """返回短线异动列表。`kind`: all / surge / limit_down / large_buy"""
    global _cached
    now = time.time()
    if not force and _cached and now - _cached[0] < _RESULT_TTL:
        payload = dict(_cached[1])
        if kind != "all":
            payload["items"] = [x for x in payload.get("items") or [] if x.get("kind") == kind]
        return payload

    umap = engine.repo.symbol_map() if hasattr(engine, "repo") else {}
    state = session_state(_now(), _now().date().isoformat())
    live = is_live(state)

    # 常驻线程在跑时由它负责扫描，这里的调用只取结果；线程没起来（例如直接
    # 用 CLI 或测试）就同步补一轮，保证接口本身不依赖启动顺序。
    if live and not _grid_rows():
        smap = engine.repo.symbol_map()
        livegrid.ensure(list(smap), smap)
    scanned = _scanner is not None and _scanner.is_alive()
    if live and not scanned:
        try:
            _scan_tick(force=force)
        except Exception:                                    # noqa: BLE001
            pass

    grid = _grid_rows()
    frames = _live_frames()
    with _LOCK:
        larges = list(_large_cache) if live else []
        sectors = list(_hot_sectors)
        history = list(_EVENTS)[:60]
    surge = _surge_items(frames, umap)
    # 表格不能只认「此刻这一帧」：一只票 10:32 拉升、10:33 回落，报表上就
    # 整个空了，而用户问的是「刚才谁在拉」。近 5 分钟命中的流水并进来，
    # 按代码去重后仍按分数排。
    have = {x["code"] for x in surge}
    recent = [e for e in history if now - e["ts"] <= 300 and e["code"] not in have]
    surge = surge + recent

    downs = _limit_down_items(engine, umap)
    items = surge + larges + downs
    rank = {"large_buy": 0, "surge": 1, "limit_down": 2}
    items.sort(key=lambda x: (rank.get(x["kind"], 9), -x["score"]))

    # 上市板只由代码段决定，四条产生路径统一在这里补，流水里的历史同一份
    for row in (*items, *history):
        board = board_of(row["code"])
        exchange = exchange_of(row["code"])
        row["board_tag"] = board_tag(row["code"], board, exchange)
        row["board_name"] = board_full(row["code"], board, exchange)

    as_of = _now().strftime("%H:%M:%S") if (grid or _live_frames()) else None
    payload = {
        "as_of": as_of,
        "session": state,
        "session_label": session_label(state),
        "live": live,
        "scan_gap": _LIVE_GAP,
        "grid_gap": _GRID_GAP,
        "grid_size": len(grid),
        "grid_ts": (dt.datetime.fromtimestamp(livegrid.stamp()).strftime("%H:%M:%S")
                    if livegrid.stamp() else None),
        "scanner": {**_scan_stat,
                    "grid": livegrid.stats()["refreshes"],
                    "running": bool(_scanner and _scanner.is_alive())},
        "sectors": sectors,
        "available": bool(items) or bool(grid),
        "summary": {
            "surge": len(surge),
            "large_buy": len(larges),
            "limit_down": len(downs),
            "total": len(items),
        },
        "items": items,
        "history": history,
    }
    _cached = (time.time(), payload)

    if kind != "all":
        out = dict(payload)
        out["items"] = [x for x in items if x.get("kind") == kind]
        return out
    return payload
