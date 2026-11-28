"""候选改参 A/B：同一面板上对照，只打印关键指标。"""

from __future__ import annotations

import copy
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in ("packages/core", "packages/data", "packages/engine", "packages/api"):
    sys.path.insert(0, str(ROOT / p))


def _metrics(rep: dict) -> dict:
    m = rep.get("metrics") or {}
    return {
        "ret": m.get("total_return"),
        "ann": m.get("annual_return"),
        "dd": m.get("max_drawdown"),
        "wr": m.get("win_rate"),
        "calmar": m.get("calmar"),
        "pf": m.get("profit_factor"),
        "closed": m.get("closed_count"),
    }


def main() -> int:
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine import backtest as bt
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_api.deps import store

    reset_market()
    mkt = get_market()
    profile = store().profile()
    days, max_codes = 750, 600

    variants: list[tuple[str, str, dict]] = []

    # ---- daban: 文档已写明 time_stop=7 优于 3
    base = copy.deepcopy(STRATEGY_MAP["daban"])
    variants.append(("daban", "baseline_ts3", base))
    v = copy.deepcopy(base)
    v["time_stop"] = 7
    variants.append(("daban", "ts7", v))
    v = copy.deepcopy(base)
    v["time_stop"] = 7
    v["gap_band"] = [2, 6]
    variants.append(("daban", "ts7_gap2_6", v))
    v = copy.deepcopy(base)
    v["time_stop"] = 7
    v["filters"] = list(base["filters"]) + [
        {"field": "ind_limit_cnt", "op": ">=", "value": 2},
    ]
    variants.append(("daban", "ts7_ind2", v))

    # ---- second 跟打板同向
    base = copy.deepcopy(STRATEGY_MAP["second"])
    variants.append(("second", "baseline_ts3", base))
    v = copy.deepcopy(base)
    v["time_stop"] = 7
    variants.append(("second", "ts7", v))
    v = copy.deepcopy(base)
    v["time_stop"] = 7
    v["gap_band"] = [2, 6]
    variants.append(("second", "ts7_gap2_6", v))

    # ---- dayvol: 方向过滤加强，少赌纯振幅
    base = copy.deepcopy(STRATEGY_MAP["dayvol"])
    variants.append(("dayvol", "baseline", base))
    v = copy.deepcopy(base)
    v["filters"] = [
        {"field": "amp5", "op": ">=", "value": 3.5},
        {"field": "amp5", "op": "<=", "value": 8},
        {"field": "amount", "op": ">=", "value": 1.0},
        {"field": "mom5", "op": ">=", "value": 3},
        {"field": "mom20", "op": ">=", "value": 5},
        {"field": "volratio", "op": ">=", "value": 1.5},
        {"field": "mainflow", "op": ">", "value": 0},
        {"field": "above_ma20", "op": "is", "value": True},
        {"field": "limit_up", "op": "is", "value": False},
    ]
    v["weights"] = {"mom5": 0.35, "volratio": 0.25, "mainflow": 0.20, "amp5": 0.20}
    v["stop_atr"] = 1.5
    v["tp1_atr"] = 1.2
    variants.append(("dayvol", "dir_strict", v))
    v2 = copy.deepcopy(v)
    v2["market_ma"] = 60
    variants.append(("dayvol", "dir_strict_ma60", v2))
    v3 = copy.deepcopy(v)
    v3["filters"] = [
        {"field": "amp5", "op": ">=", "value": 3},
        {"field": "amp5", "op": "<=", "value": 9},
        {"field": "amount", "op": ">=", "value": 0.8},
        {"field": "mom5", "op": ">=", "value": 2},
        {"field": "volratio", "op": ">=", "value": 1.4},
        {"field": "mainflow", "op": ">", "value": 0},
        {"field": "above_ma20", "op": "is", "value": True},
        {"field": "limit_up", "op": "is", "value": False},
        {"field": "pullback5", "op": "<=", "value": 4},
    ]
    v3["weights"] = {"mom5": 0.30, "volratio": 0.25, "mainflow": 0.25, "amp5": 0.20}
    variants.append(("dayvol", "pullback_soft", v3))
    v4 = copy.deepcopy(v3)
    v4["market_ma"] = 60
    variants.append(("dayvol", "pullback_ma60", v4))

    # ---- trend: 略收紧末段 + 提高量能门槛
    base = copy.deepcopy(STRATEGY_MAP["trend"])
    variants.append(("trend", "baseline", base))
    v = copy.deepcopy(base)
    v["filters"] = [
        {"field": "mom5", "op": "<=", "value": 10},
        {"field": "mom60", "op": "<=", "value": 40},
        {"field": "volratio", "op": ">=", "value": 1.5},
        {"field": "mom20", "op": ">=", "value": 10},
        {"field": "above_ma20", "op": "is", "value": True},
        {"field": "mainflow", "op": ">", "value": 0},
    ]
    variants.append(("trend", "tighter", v))

    print(f"{'sid':8} {'variant':18} {'ret':>8} {'ann':>8} {'dd':>8} {'wr':>7} {'cal':>7} {'pf':>6} {'n':>5}  sec")
    for sid, name, spec in variants:
        t0 = time.monotonic()
        rep = bt.run_backtest(mkt, spec, days=days, max_codes=max_codes,
                              capital=1_000_000.0, profile=profile)
        m = _metrics(rep)
        print(
            f"{sid:8} {name:18} "
            f"{m['ret']!s:>8} {m['ann']!s:>8} {m['dd']!s:>8} "
            f"{m['wr']!s:>7} {m['calmar']!s:>7} {m['pf']!s:>6} "
            f"{m['closed']!s:>5}  {time.monotonic()-t0:4.1f}s",
            flush=True,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
