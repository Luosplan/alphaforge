"""Stack best round9 patches; confirm final numbers."""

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
            f"{sid:8} {name:20} d{days} "
            f"ret={m['total_return']!s:>8} wr={m['win_rate']!s:>6} "
            f"dd={m['max_drawdown']!s:>8} cal={m['calmar']!s:>7} n={m['closed_count']}",
            flush=True,
        )


def main() -> int:
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_api.deps import store

    reset_market()
    mkt = get_market()
    profile = store().profile()

    for sid in ("daban", "second", "dayvol", "trend"):
        show(mkt, profile, sid, "current", copy.deepcopy(STRATEGY_MAP[sid]))

    # stack extras on new daban base
    d = copy.deepcopy(STRATEGY_MAP["daban"])
    d["weights"] = {
        "ind_limit_cnt": 0.30, "volratio": 0.24,
        "ind_strength": 0.28, "ind_rank_pct": 0.18,
    }
    show(mkt, profile, "daban", "ts11_wstr", d)

    s = copy.deepcopy(STRATEGY_MAP["second"])
    s["time_stop"] = 11
    show(mkt, profile, "second", "gap05_ts11", s)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
