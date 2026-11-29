"""Dump loss vs win trade traits for current strategies."""

from __future__ import annotations

import copy
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in ("packages/core", "packages/data", "packages/engine", "packages/api"):
    sys.path.insert(0, str(ROOT / p))


def summarize(name: str, sells: list[dict]) -> None:
    if not sells:
        print(f"{name}: no sells", flush=True)
        return
    wins = [t for t in sells if (t.get("pnl") or 0) > 0]
    losses = [t for t in sells if (t.get("pnl") or 0) <= 0]
    print(
        f"\n=== {name} n={len(sells)} win={len(wins)} loss={len(losses)} ===",
        flush=True,
    )
    for label, group in (("WIN", wins), ("LOSS", losses)):
        if not group:
            continue
        holds = [t.get("hold_days") or 0 for t in group]
        pnls = [t.get("pnl_pct") or 0 for t in group]
        reasons: dict[str, int] = {}
        for t in group:
            r = str(t.get("reason") or t.get("exit") or "?")
            reasons[r] = reasons.get(r, 0) + 1
        print(
            f"  {label}: avg_pnl_pct={statistics.fmean(pnls):+.2f} "
            f"avg_hold={statistics.fmean(holds):.1f} "
            f"med_pnl={statistics.median(pnls):+.2f}",
            flush=True,
        )
        top = sorted(reasons.items(), key=lambda x: -x[1])[:8]
        print(f"    exits: {top}", flush=True)


def main() -> int:
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine import backtest as bt
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_api.deps import store

    reset_market()
    mkt = get_market()
    profile = store().profile()

    for sid in ("daban", "second", "dayvol", "trend"):
        spec = copy.deepcopy(STRATEGY_MAP[sid])
        for days in (750, 250):
            rep = bt.run_backtest(
                mkt, spec, days=days, max_codes=600,
                capital=1_000_000.0, profile=profile,
            )
            sells = [
                t for t in (rep.get("trades") or [])
                if t.get("side") == "SELL" and t.get("pnl") is not None
            ]
            summarize(f"{sid}@{days}", sells)
            # sample a few worst losses
            worst = sorted(sells, key=lambda t: t.get("pnl") or 0)[:5]
            for t in worst:
                print(
                    f"    worst {t.get('code')} {t.get('date')} "
                    f"pnl%={t.get('pnl_pct')} hold={t.get('hold_days')} "
                    f"reason={t.get('reason') or t.get('exit')}",
                    flush=True,
                )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
