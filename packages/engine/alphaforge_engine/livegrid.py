"""全市场实时网格：一次拿到「此刻每只票的涨幅与成交额」。

盘中三个问题都从这里出：

1. 热点页的行业榜 —— 129 个二级行业按成分股成交额加权，自算比拉上游板块
   接口更细（东财板块榜会整机拉黑，新浪行业只有 49 个粗粒度分类）。
2. 异动的盯盘池 —— 今天涨幅前 130 + 成交额前 90，而不是昨天的因子表。
3. 分组统计（谁在涨、涨了多少家）—— 一眼全覆盖，没有采样偏差。

刷新成本：5582 只票按 800 一块分 7 个请求，约 2s。15s 一轮，常驻单线程。
"""

from __future__ import annotations

import datetime as dt
import threading
import time

from alphaforge_core.market_session import is_live, session_state

GAP = 15.0

_rows: dict[str, dict] = {}
_ts = 0.0
_codes: list[str] = []
_meta: dict[str, dict] = {}
_busy = False
_lock = threading.Lock()
_thread: threading.Thread | None = None
_stat = {"refreshes": 0, "failures": 0, "error": ""}


def refresh(force: bool = False) -> bool:
    """拉一轮全市场报价。返回是否真的刷新了。"""
    global _rows, _ts, _busy
    with _lock:
        if _busy:
            return False
        if not force and _ts and time.time() - _ts < GAP:
            return False
        codes = _codes
        _busy = True
    if not codes:
        with _lock:
            _busy = False
        return False

    try:
        from alphaforge_data.sources import sina

        quotes = sina.realtime(codes, chunk=800)
        if not quotes:
            with _lock:
                _stat["failures"] += 1
            return False
        rows = {}
        for code, q in quotes.items():
            name = q.get("name") or code
            rows[code] = {
                "code": code,
                "name": name,
                "is_st": "ST" in name,
                "price": float(q.get("price") or 0),
                "prev_close": float(q.get("prev_close") or 0),
                "change_pct": float(q.get("change_pct") or 0),
                "amount": float(q.get("amount") or 0),
                "volume": float(q.get("volume") or 0),
                "high": float(q.get("high") or 0),
                "low": float(q.get("low") or 0),
                "open": float(q.get("open") or 0),
                "industry": (_meta.get(code) or {}).get("industry") or "",
                "float_mv": float((_meta.get(code) or {}).get("float_mv") or 0),
            }
        with _lock:
            _rows = rows
            _ts = time.time()
            _stat["refreshes"] += 1
            _stat["error"] = ""
        return True
    except Exception as exc:                                  # noqa: BLE001
        with _lock:
            _stat["failures"] += 1
            _stat["error"] = f"{type(exc).__name__}: {exc}"
        return False
    finally:
        with _lock:
            _busy = False


def rows() -> dict[str, dict]:
    with _lock:
        return _rows


def stamp() -> float:
    with _lock:
        return _ts


def stats() -> dict:
    with _lock:
        return {**_stat, "size": len(_rows), "ts": _ts, "running": bool(
            _thread and _thread.is_alive())}


def _loop() -> None:
    while True:
        try:
            if is_live(session_state(dt.datetime.now(), dt.date.today().isoformat())):
                refresh(force=True)
        except Exception as exc:                              # noqa: BLE001
            with _lock:
                _stat["error"] = f"{type(exc).__name__}: {exc}"
        time.sleep(GAP)


def ensure(codes: list[str], meta: dict[str, dict]) -> None:
    """注入股票池与静态字段。只生效一次：扫描线程起来之前调用时用它兜底。

    `meta` 每项至少要 `industry` 与 `float_mv`——板块横截面要按流通市值加权，
    用成交额加权会把「一两只热门票」放大成整个板块的涨幅（新股 +283% 能把
    「自动化设备」从 4% 拉到 18%）。
    """
    global _codes, _meta
    with _lock:
        if _codes:
            return
        _codes = list(codes)
        _meta = {c: dict(meta.get(c) or {}) for c in codes}


def start(codes: list[str], meta: dict[str, dict]) -> bool:
    """启动常驻刷新线程。"""
    global _thread
    ensure(codes, meta)
    if _thread and _thread.is_alive():
        return False
    _thread = threading.Thread(target=_loop, name="live-grid", daemon=True)
    _thread.start()
    return True
