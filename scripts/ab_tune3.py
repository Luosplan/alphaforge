"""日波均值回归 / 突破续写；一进二 ind2_ts7。"""

from __future__ import annotations

import copy
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in ("packages/core", "packages/data", "packages/engine", "packages/api"):
    sys.path.insert(0, str(ROOT / p))


def go(mkt, profile, sid, name, spec):
    from alphaforge_engine import backtest as bt
    t0 = time.monotonic()
    r = bt.run_backtest(mkt, spec, days=750, max_codes=600,
                        capital=1_000_000.0, profile=profile)
    m = r["metrics"]
    print(
        f"{sid:8} {name:20} "
        f"ret={m['total_return']!s:>8} ann={m['annual_return']!s:>8} "
        f"dd={m['max_drawdown']!s:>8} wr={m['win_rate']!s:>6} "
        f"cal={m['calmar']!s:>7} pf={m['profit_factor']!s:>5} "
        f"n={m['closed_count']!s:>4} {time.monotonic() - t0:4.1f}s",
        flush=True,
    )


def main() -> int:
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_api.deps import store

    reset_market()
    mkt = get_market()
    profile = store().profile()

    s = copy.deepcopy(STRATEGY_MAP["second"])
    s["time_stop"] = 7
    s["filters"] = s["filters"] + [
        {"field": "ind_limit_cnt", "op": ">=", "value": 2},
    ]
    go(mkt, profile, "second", "ind2_ts7", s)

    base = STRATEGY_MAP["dayvol"]
    variants = [
        ("mr_pb", dict(
            filters=[
                {"field": "amp5", "op": ">=", "value": 3},
                {"field": "amp5", "op": "<=", "value": 9},
                {"field": "amount", "op": ">=", "value": 0.8},
                {"field": "change_pct", "op": "<=", "value": 0},
                {"field": "change_pct", "op": ">=", "value": -4},
                {"field": "pullback5", "op": ">=", "value": 2},
                {"field": "pullback5", "op": "<=", "value": 7},
                {"field": "mainflow", "op": ">", "value": 0},
                {"field": "above_ma20", "op": "is", "value": True},
                {"field": "limit_up", "op": "is", "value": False},
            ],
            # pullback5 方向是「越小越好」，均值回归只当过滤，不进权重。
            weights={"mainflow": 0.35, "volratio": 0.30, "amp5": 0.20, "mom20": 0.15},
            market_ma=60, time_stop=2, stop_atr=1.2, tp1_atr=1.8, tp2_atr=3.0,
            allow_add=False,
        )),
        ("mr_pb_ts1", dict(
            filters=[
                {"field": "amp5", "op": ">=", "value": 3},
                {"field": "amp5", "op": "<=", "value": 9},
                {"field": "amount", "op": ">=", "value": 0.8},
                {"field": "change_pct", "op": "<=", "value": 0},
                {"field": "change_pct", "op": ">=", "value": -4},
                {"field": "pullback5", "op": ">=", "value": 2},
                {"field": "pullback5", "op": "<=", "value": 7},
                {"field": "mainflow", "op": ">", "value": 0},
                {"field": "above_ma20", "op": "is", "value": True},
                {"field": "limit_up", "op": "is", "value": False},
            ],
            weights={"mainflow": 0.35, "volratio": 0.30, "amp5": 0.20, "mom20": 0.15},
            market_ma=60, time_stop=1, stop_atr=1.2, tp1_atr=1.8, tp2_atr=3.0,
            allow_add=False,
        )),
        ("mr_red_vol", dict(
            filters=[
                {"field": "amp5", "op": ">=", "value": 3.5},
                {"field": "amp5", "op": "<=", "value": 10},
                {"field": "amount", "op": ">=", "value": 1.0},
                {"field": "change_pct", "op": "<", "value": 0},
                {"field": "change_pct", "op": ">=", "value": -5},
                {"field": "volratio", "op": ">=", "value": 1.3},
                {"field": "mainflow", "op": ">", "value": 0},
                {"field": "above_ma20", "op": "is", "value": True},
                {"field": "limit_up", "op": "is", "value": False},
            ],
            weights={"mainflow": 0.35, "volratio": 0.30, "amp5": 0.20, "mom20": 0.15},
            market_ma=60, time_stop=2, stop_atr=1.5, tp1_atr=2.0, tp2_atr=3.5,
            allow_add=False, gap_gate=True,
        )),
        ("cont_nh20", dict(
            filters=[
                {"field": "amp5", "op": ">=", "value": 3},
                {"field": "amp5", "op": "<=", "value": 8},
                {"field": "amount", "op": ">=", "value": 1.0},
                {"field": "new_high20", "op": "is", "value": True},
                {"field": "mom5", "op": ">=", "value": 2},
                {"field": "mom5", "op": "<=", "value": 10},
                {"field": "volratio", "op": ">=", "value": 1.5},
                {"field": "mainflow", "op": ">", "value": 0},
                {"field": "limit_up", "op": "is", "value": False},
            ],
            weights={"mom5": 0.30, "volratio": 0.30, "mainflow": 0.25, "amp5": 0.15},
            market_ma=60, time_stop=2, stop_atr=1.5, tp1_atr=2.0, tp2_atr=3.5,
            allow_add=False, gap_gate=False,
        )),
        ("mr_tight", dict(
            filters=[
                {"field": "amp5", "op": ">=", "value": 4},
                {"field": "amp5", "op": "<=", "value": 8},
                {"field": "amount", "op": ">=", "value": 1.5},
                {"field": "change_pct", "op": "<=", "value": -0.5},
                {"field": "change_pct", "op": ">=", "value": -3.5},
                {"field": "pullback5", "op": ">=", "value": 2},
                {"field": "pullback5", "op": "<=", "value": 5},
                {"field": "volratio", "op": ">=", "value": 1.2},
                {"field": "mainflow", "op": ">", "value": 0},
                {"field": "above_ma20", "op": "is", "value": True},
                {"field": "limit_up", "op": "is", "value": False},
            ],
            weights={"mainflow": 0.35, "pullback5": 0.25, "volratio": 0.20, "amp5": 0.20},
            market_ma=60, time_stop=2, stop_atr=1.2, tp1_atr=2.0, tp2_atr=3.5,
            allow_add=False,
        )),
    ]
    for name, patch in variants:
        spec = copy.deepcopy(base)
        spec.update(patch)
        go(mkt, profile, "dayvol", name, spec)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
