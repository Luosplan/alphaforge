"""Confirm round11 STRATEGY_MAP after dual-ok apply."""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in ("packages/core", "packages/data", "packages/engine", "packages/api"):
    sys.path.insert(0, str(ROOT / p))


def main() -> int:
    from alphaforge_engine import backtest as bt
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_api.deps import store

    reset_market()
    mkt = get_market()
    profile = store().profile()
    out: dict = {}
    for sid in ("daban", "second", "dayvol", "trend"):
        out[sid] = {}
        for days in (750, 250):
            m = bt.run_backtest(
                mkt, copy.deepcopy(STRATEGY_MAP[sid]),
                days=days, max_codes=600, capital=1_000_000.0, profile=profile,
            )["metrics"]
            row = {
                "ret": m["total_return"], "wr": m["win_rate"], "dd": m["max_drawdown"],
                "cal": m["calmar"], "n": m["closed_count"], "ann": m["annual_return"],
            }
            out[sid][str(days)] = row
            print(
                f"{sid:8} d{days} ret={row['ret']!s:>8} wr={row['wr']!s:>6} "
                f"dd={row['dd']!s:>8} cal={row['cal']!s:>7} n={row['n']}",
                flush=True,
            )
    path = ROOT / "data" / "round11_final.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
