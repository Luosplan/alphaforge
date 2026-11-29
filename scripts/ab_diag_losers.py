"""Dump loser traits for daban/second/dayvol to invent next filters."""

from __future__ import annotations

import copy
import statistics
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in ("packages/core", "packages/data", "packages/engine", "packages/api"):
    sys.path.insert(0, str(ROOT / p))


def summarize(trades: list[dict], label: str) -> None:
    wins = [t for t in trades if float(t.get("pnl_pct") or t.get("return_pct") or 0) > 0]
    losses = [t for t in trades if float(t.get("pnl_pct") or t.get("return_pct") or 0) <= 0]
    print(f"\n=== {label} n={len(trades)} win={len(wins)} loss={len(losses)} ===", flush=True)
    if not trades:
        return
    # discover keys
    sample = trades[0]
    keys = [k for k in sample.keys() if k not in ("code", "name", "entry_date", "exit_date")]
    print("keys:", ", ".join(sorted(keys)[:40]), flush=True)

    def num(t, *names):
        for n in names:
            if n in t and t[n] is not None:
                try:
                    return float(t[n])
                except (TypeError, ValueError):
                    pass
        return None

    for side, bucket in (("WIN", wins), ("LOSS", losses)):
        if not bucket:
            continue
        fields = [
            ("pnl", ("pnl_pct", "return_pct", "pnl")),
            ("hold", ("hold_days", "days", "bars")),
            ("gap", ("gap_pct", "open_gap", "entry_gap")),
            ("vr", ("volratio", "entry_volratio")),
            ("ind", ("ind_limit_cnt", "entry_ind_limit_cnt")),
            ("amt", ("amount", "entry_amount")),
            ("flow", ("mainflow", "entry_mainflow")),
            ("amp", ("amp5", "entry_amp5")),
            ("mom5", ("mom5", "entry_mom5")),
            ("chg", ("change_pct", "entry_change_pct")),
            ("lc", ("limit_cnt", "entry_limit_cnt", "board")),
        ]
        parts = []
        for name, aliases in fields:
            vals = [v for v in (num(t, *aliases) for t in bucket) if v is not None]
            if vals:
                parts.append(f"{name}={statistics.fmean(vals):.3f}/{statistics.median(vals):.3f}")
        print(f"  {side}: {', '.join(parts)}", flush=True)

    # reason / exit
    reasons = Counter(str(t.get("exit_reason") or t.get("reason") or t.get("exit") or "?") for t in losses)
    print("  loss_exit:", dict(reasons.most_common(8)), flush=True)


def closed_trades(report: dict) -> list[dict]:
    for key in ("trades", "closed", "closed_trades", "history"):
        v = report.get(key)
        if isinstance(v, list) and v:
            return v
    eq = report.get("equity") or {}
    if isinstance(eq, dict):
        for key in ("trades", "closed"):
            v = eq.get(key)
            if isinstance(v, list) and v:
                return v
    return []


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
        rep = bt.run_backtest(
            mkt, spec, days=750, max_codes=600, capital=1_000_000.0, profile=profile,
        )
        m = rep.get("metrics") or {}
        print(
            f"{sid}: ret={m.get('total_return')} wr={m.get('win_rate')} "
            f"dd={m.get('max_drawdown')} n={m.get('closed_count')}",
            flush=True,
        )
        trades = closed_trades(rep)
        if not trades:
            # probe structure
            print("  report_top_keys:", sorted(rep.keys()), flush=True)
            continue
        summarize(trades, sid)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
