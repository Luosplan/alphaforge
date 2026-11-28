"""第二轮细测：拆开 ind2 / ts，继续挖日波正期望。"""

from __future__ import annotations

import copy
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in ("packages/core", "packages/data", "packages/engine", "packages/api"):
    sys.path.insert(0, str(ROOT / p))


def _m(rep: dict) -> dict:
    m = rep.get("metrics") or {}
    return {k: m.get(k) for k in (
        "total_return", "annual_return", "max_drawdown", "win_rate",
        "calmar", "profit_factor", "closed_count")}


def run(mkt, profile, sid: str, name: str, spec: dict, days=750) -> None:
    t0 = time.monotonic()
    rep = __import__("alphaforge_engine.backtest", fromlist=["run_backtest"]).run_backtest(
        mkt, spec, days=days, max_codes=600, capital=1_000_000.0, profile=profile)
    m = _m(rep)
    print(
        f"{sid:8} {name:22} "
        f"ret={m['total_return']!s:>8} ann={m['annual_return']!s:>8} "
        f"dd={m['max_drawdown']!s:>8} wr={m['win_rate']!s:>6} "
        f"cal={m['calmar']!s:>7} pf={m['profit_factor']!s:>5} "
        f"n={m['closed_count']!s:>4}  {time.monotonic()-t0:4.1f}s",
        flush=True,
    )


def main() -> int:
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_api.deps import store

    reset_market()
    mkt = get_market()
    profile = store().profile()

    daban = STRATEGY_MAP["daban"]
    second = STRATEGY_MAP["second"]
    dayvol = STRATEGY_MAP["dayvol"]

    # daban 拆开
    for name, patch in [
        ("baseline", {}),
        ("ind2", {"filters": daban["filters"] + [
            {"field": "ind_limit_cnt", "op": ">=", "value": 2}]}),
        ("ind2_amt1", {"filters": [
            {"field": "limit_up", "op": "is", "value": True},
            {"field": "amount", "op": ">=", "value": 1.0},
            {"field": "ind_limit_cnt", "op": ">=", "value": 2},
        ]}),
        ("ind3", {"filters": daban["filters"] + [
            {"field": "ind_limit_cnt", "op": ">=", "value": 3}]}),
        ("ind2_ts5", {"time_stop": 5, "filters": daban["filters"] + [
            {"field": "ind_limit_cnt", "op": ">=", "value": 2}]}),
        ("ind2_ts7", {"time_stop": 7, "filters": daban["filters"] + [
            {"field": "ind_limit_cnt", "op": ">=", "value": 2}]}),
        ("ind2_vr15", {"filters": daban["filters"] + [
            {"field": "ind_limit_cnt", "op": ">=", "value": 2},
            {"field": "volratio", "op": ">=", "value": 1.5},
        ]}),
    ]:
        spec = copy.deepcopy(daban)
        spec.update(patch)
        run(mkt, profile, "daban", name, spec)

    for name, patch in [
        ("baseline", {}),
        ("ind2", {"filters": second["filters"] + [
            {"field": "ind_limit_cnt", "op": ">=", "value": 2}]}),
        ("ind2_amt1", {"filters": [
            {"field": "limit_up", "op": "is", "value": True},
            {"field": "amount", "op": ">=", "value": 1.0},
            {"field": "ind_limit_cnt", "op": ">=", "value": 2},
        ]}),
        ("ind2_ts5", {"time_stop": 5, "filters": second["filters"] + [
            {"field": "ind_limit_cnt", "op": ">=", "value": 2}]}),
    ]:
        spec = copy.deepcopy(second)
        spec.update(patch)
        run(mkt, profile, "second", name, spec)

    # dayvol：抬胜率 + 纠偏盈亏比
    soft_filters = [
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
    for name, patch in [
        ("baseline", {}),
        ("pb_ma60", {
            "filters": soft_filters, "market_ma": 60,
            "weights": {"mom5": 0.30, "volratio": 0.25, "mainflow": 0.25, "amp5": 0.20},
            "stop_atr": 1.0, "tp1_atr": 1.2,
        }),
        ("pb_ma60_asym", {
            "filters": soft_filters, "market_ma": 60,
            "weights": {"mom5": 0.30, "volratio": 0.25, "mainflow": 0.25, "amp5": 0.20},
            "stop_atr": 1.0, "tp1_atr": 1.8, "tp2_atr": 3.0,
        }),
        ("pb_ma60_ts2", {
            "filters": soft_filters, "market_ma": 60, "time_stop": 2,
            "weights": {"mom5": 0.30, "volratio": 0.25, "mainflow": 0.25, "amp5": 0.20},
            "stop_atr": 1.2, "tp1_atr": 1.8, "tp2_atr": 3.0,
        }),
        ("pb_ma120", {
            "filters": soft_filters, "market_ma": 120,
            "weights": {"mom5": 0.30, "volratio": 0.25, "mainflow": 0.25, "amp5": 0.20},
        }),
        ("ind_strength", {
            "filters": soft_filters + [
                {"field": "ind_strength", "op": ">=", "value": 1.0},
            ],
            "market_ma": 60,
            "weights": {"mom5": 0.28, "volratio": 0.22, "ind_strength": 0.25, "amp5": 0.25},
            "stop_atr": 1.2, "tp1_atr": 1.8, "time_stop": 2,
        }),
        ("chg2_ma60_ts2", {
            "filters": [
                {"field": "amp5", "op": ">=", "value": 3},
                {"field": "amp5", "op": "<=", "value": 9},
                {"field": "amount", "op": ">=", "value": 0.8},
                {"field": "change_pct", "op": ">=", "value": 2},
                {"field": "mom5", "op": ">=", "value": 2},
                {"field": "volratio", "op": ">=", "value": 1.4},
                {"field": "mainflow", "op": ">", "value": 0},
                {"field": "above_ma20", "op": "is", "value": True},
                {"field": "limit_up", "op": "is", "value": False},
            ],
            "market_ma": 60, "time_stop": 2,
            "weights": {"mom5": 0.30, "volratio": 0.25, "mainflow": 0.25, "amp5": 0.20},
            "stop_atr": 1.2, "tp1_atr": 1.8, "tp2_atr": 3.0,
        }),
    ]:
        spec = copy.deepcopy(dayvol)
        spec.update(patch)
        run(mkt, profile, "dayvol", name, spec)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
