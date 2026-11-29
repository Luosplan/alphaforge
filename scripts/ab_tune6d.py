"""daban weight+atr combo check."""

from __future__ import annotations

import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in ("packages/core", "packages/data", "packages/engine", "packages/api"):
    sys.path.insert(0, str(ROOT / p))

EPS = 1e-9


def M(r):
    m = r["metrics"]
    return {
        "ret": float(m["total_return"]),
        "wr": float(m["win_rate"]),
        "dd": float(m["max_drawdown"]),
    }


def P(b, c):
    dr = c["ret"] - b["ret"]
    dw = c["wr"] - b["wr"]
    dd = c["dd"] - b["dd"]
    worse = dr < -EPS or dw < -EPS or dd < -EPS
    better = dr > EPS or dw > EPS or dd > EPS
    return (not worse and better), dr, dw, dd


def main():
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine import backtest as bt
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_api.deps import store

    reset_market()
    mkt = get_market()
    profile = store().profile()
    base = STRATEGY_MAP["daban"]
    variants = [
        ("atr_run", {
            "stop_atr": 2.2, "tp1_atr": 2.6, "tp2_atr": 5.5,
        }),
        ("w_ilift", {"weights": {
            "ind_limit_cnt": 0.38, "volratio": 0.24,
            "ind_strength": 0.22, "ind_rank_pct": 0.16,
        }}),
        ("w_ilift_atr", {
            "stop_atr": 2.2, "tp1_atr": 2.6, "tp2_atr": 5.5,
            "weights": {
                "ind_limit_cnt": 0.38, "volratio": 0.24,
                "ind_strength": 0.22, "ind_rank_pct": 0.16,
            },
        }),
        ("w_mix_atr", {
            "stop_atr": 2.2, "tp1_atr": 2.6, "tp2_atr": 5.5,
            "weights": {
                "ind_limit_cnt": 0.32, "volratio": 0.28,
                "ind_strength": 0.24, "ind_rank_pct": 0.16,
            },
        }),
    ]
    for label, patch in variants:
        print("===", label, flush=True)
        dual = True
        for days in (750, 250):
            b = M(bt.run_backtest(
                mkt, copy.deepcopy(base), days=days, max_codes=600,
                capital=1_000_000.0, profile=profile,
            ))
            spec = copy.deepcopy(base)
            spec.update(patch)
            c = M(bt.run_backtest(
                mkt, spec, days=days, max_codes=600,
                capital=1_000_000.0, profile=profile,
            ))
            ok, dr, dw, dd = P(b, c)
            dual = dual and ok
            print(
                f" d{days} ok={ok} ret {b['ret']}->{c['ret']} "
                f"dret={dr:+.4f} dwr={dw:+.2f} ddd={dd:+.4f}",
                flush=True,
            )
        print(" DUAL" if dual else " FAIL", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
