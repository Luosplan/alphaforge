"""dayvol dual-window confirm."""

from __future__ import annotations

import copy
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in ("packages/core", "packages/data", "packages/engine", "packages/api"):
    sys.path.insert(0, str(ROOT / p))


def main() -> int:
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine import backtest as bt
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_api.deps import store

    reset_market()
    mkt = get_market()
    profile = store().profile()
    base = STRATEGY_MAP["dayvol"]

    soft_amp3 = [
        {"field": "amp5", "op": ">=", "value": 3.0},
        {"field": "amp5", "op": "<=", "value": 10},
        {"field": "amount", "op": ">=", "value": 1.0},
        {"field": "change_pct", "op": "<", "value": 0},
        {"field": "change_pct", "op": ">=", "value": -5},
        {"field": "volratio", "op": ">=", "value": 1.3},
        {"field": "mainflow", "op": ">", "value": 0},
        {"field": "above_ma20", "op": "is", "value": True},
        {"field": "limit_up", "op": "is", "value": False},
    ]
    soft_combo = [
        {"field": "amp5", "op": ">=", "value": 3.0},
        {"field": "amp5", "op": "<=", "value": 10},
        {"field": "amount", "op": ">=", "value": 0.8},
        {"field": "change_pct", "op": "<", "value": 0},
        {"field": "change_pct", "op": ">=", "value": -6},
        {"field": "volratio", "op": ">=", "value": 1.2},
        {"field": "mainflow", "op": ">", "value": 0},
        {"field": "above_ma20", "op": "is", "value": True},
        {"field": "limit_up", "op": "is", "value": False},
    ]
    variants = {
        "baseline": {},
        "soft_amp3": {"filters": soft_amp3},
        "soft_combo": {"filters": soft_combo},
        "top2": {"top_n": 2},
        "soft_amp3_top2": {"top_n": 2, "filters": soft_amp3},
        "soft_combo_top2": {"top_n": 2, "filters": soft_combo},
    }
    for days in (750, 250):
        print("=== days", days, "===", flush=True)
        for name, patch in variants.items():
            spec = copy.deepcopy(base)
            spec.update(patch)
            t0 = time.monotonic()
            m = bt.run_backtest(
                mkt, spec, days=days, max_codes=600,
                capital=1_000_000.0, profile=profile,
            )["metrics"]
            elapsed = time.monotonic() - t0
            print(
                f"{name:18} ret={m['total_return']!s:>8} "
                f"dd={m['max_drawdown']!s:>8} wr={m['win_rate']!s:>6} "
                f"cal={m['calmar']!s:>7} pf={m['profit_factor']!s:>5} "
                f"n={m['closed_count']!s:>4} {elapsed:4.1f}s",
                flush=True,
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
