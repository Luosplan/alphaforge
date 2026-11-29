from __future__ import annotations

import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in ("packages/core", "packages/data", "packages/engine", "packages/api"):
    sys.path.insert(0, str(ROOT / p))


def show(mkt, profile, sid, name, spec):
    from alphaforge_engine import backtest as bt
    for days in (750, 250):
        m = bt.run_backtest(
            mkt, spec, days=days, max_codes=600, capital=1_000_000.0, profile=profile,
        )["metrics"]
        print(
            f"{sid:8} {name:18} d{days} "
            f"ret={m['total_return']!s:>8} wr={m['win_rate']!s:>6} "
            f"dd={m['max_drawdown']!s:>8} n={m['closed_count']}",
            flush=True,
        )


def main() -> int:
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_api.deps import store

    reset_market()
    mkt = get_market()
    profile = store().profile()

    d = copy.deepcopy(STRATEGY_MAP["daban"])
    d["tp2_atr"] = 6.0
    show(mkt, profile, "daban", "base_tp60", d)
    d2 = copy.deepcopy(d)
    d2["gap_band"] = [0.5, 7]
    show(mkt, profile, "daban", "gap05", d2)

    s = copy.deepcopy(STRATEGY_MAP["second"])
    s["sent_min_top"] = 6
    s["time_stop"] = 10
    s["tp2_atr"] = 6.0
    show(mkt, profile, "second", "sent6_ts10_tp60", s)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
