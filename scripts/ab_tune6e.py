"""Re-verify second/daban patches on CURRENT STRATEGY_MAP baseline."""

from __future__ import annotations

import copy
import json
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
        "cal": m.get("calmar"),
        "n": m.get("closed_count"),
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
    accepted = []

    patches = {
        "second": [
            ("w_ilift_atr", {
                "stop_atr": 2.2, "tp1_atr": 2.6, "tp2_atr": 5.5,
                "weights": {
                    "ind_limit_cnt": 0.38, "volratio": 0.24,
                    "ind_strength": 0.22, "ind_rank_pct": 0.16,
                },
            }),
            ("atr_run", {
                "stop_atr": 2.2, "tp1_atr": 2.6, "tp2_atr": 5.5,
            }),
            ("w_ilift", {"weights": {
                "ind_limit_cnt": 0.38, "volratio": 0.24,
                "ind_strength": 0.22, "ind_rank_pct": 0.16,
            }}),
        ],
        "daban": [
            ("w_ilift_atr", {
                "stop_atr": 2.2, "tp1_atr": 2.6, "tp2_atr": 5.5,
                "weights": {
                    "ind_limit_cnt": 0.38, "volratio": 0.24,
                    "ind_strength": 0.22, "ind_rank_pct": 0.16,
                },
            }),
            ("atr_run", {
                "stop_atr": 2.2, "tp1_atr": 2.6, "tp2_atr": 5.5,
            }),
            ("w_ilift", {"weights": {
                "ind_limit_cnt": 0.38, "volratio": 0.24,
                "ind_strength": 0.22, "ind_rank_pct": 0.16,
            }}),
        ],
        "dayvol": [
            ("tp22_check", {"tp1_atr": 2.2}),
            ("tp22_atr55", {
                "stop_atr": 1.5, "tp1_atr": 2.2, "tp2_atr": 3.8,
            }),
        ],
    }

    for sid, variants in patches.items():
        base = STRATEGY_MAP[sid]
        print(f"=== {sid} base gap={base.get('gap_band')} "
              f"w={base.get('weights')} tp1={base.get('tp1_atr')} ===",
              flush=True)
        for name, patch in variants:
            dual = True
            ms = {}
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
                ms[days] = c
                print(
                    f" {name} d{days} ok={ok} "
                    f"{b['ret']}->{c['ret']} wr {b['wr']}->{c['wr']} "
                    f"dd {b['dd']}->{c['dd']} "
                    f"dret={dr:+.4f} dwr={dw:+.2f} ddd={dd:+.4f}",
                    flush=True,
                )
            if dual:
                accepted.append({"sid": sid, "name": name, "patch": patch,
                                 "m750": ms[750], "m250": ms[250]})
                print(f"  DUAL-OK {sid}/{name}", flush=True)

    out = ROOT / "data" / "ab_tune6e_accept.json"
    out.write_text(json.dumps(accepted, ensure_ascii=False, indent=2, default=str),
                   encoding="utf-8")
    print(f"wrote {len(accepted)} -> {out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
