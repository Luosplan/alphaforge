"""Verify pending dual-ok patches vs CURRENT STRATEGY_MAP, then report best."""

from __future__ import annotations

import copy
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in ("packages/core", "packages/data", "packages/engine", "packages/api"):
    sys.path.insert(0, str(ROOT / p))

EPS = 1e-9


def metrics(rep: dict) -> dict:
    m = rep["metrics"]
    return {
        "ret": float(m["total_return"]),
        "wr": float(m["win_rate"]),
        "dd": float(m["max_drawdown"]),
        "cal": m.get("calmar"),
        "pf": m.get("profit_factor"),
        "n": m.get("closed_count"),
        "ann": m.get("annual_return"),
    }


def pareto(base: dict, cand: dict) -> tuple[bool, str]:
    dr = cand["ret"] - base["ret"]
    dw = cand["wr"] - base["wr"]
    dd = cand["dd"] - base["dd"]
    worse = dr < -EPS or dw < -EPS or dd < -EPS
    better = dr > EPS or dw > EPS or dd > EPS
    if worse or not better:
        return False, f"reject dret={dr:+.4f} dwr={dw:+.2f} ddd={dd:+.4f}"
    parts = []
    if dr > EPS:
        parts.append("ret+")
    if dw > EPS:
        parts.append("wr+")
    if dd > EPS:
        parts.append("dd+")
    return True, "ACCEPT:" + ",".join(parts) + f" dret={dr:+.4f} dwr={dw:+.2f} ddd={dd:+.4f}"


def go(mkt, profile, spec, days: int) -> dict:
    from alphaforge_engine import backtest as bt
    return metrics(bt.run_backtest(
        mkt, spec, days=days, max_codes=600, capital=1_000_000.0, profile=profile,
    ))


def main() -> int:
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_api.deps import store

    reset_market()
    mkt = get_market()
    profile = store().profile()

    candidates = {
        "daban": [
            ("sent6_ts9", {"sent_min_top": 6, "time_stop": 9}),
            ("sent6", {"sent_min_top": 6}),
            ("ts9", {"time_stop": 9}),
            ("sent6_ts8", {"sent_min_top": 6, "time_stop": 8}),
            ("w_ilift", {"weights": {
                "ind_limit_cnt": 0.38, "volratio": 0.24,
                "ind_strength": 0.22, "ind_rank_pct": 0.16,
            }}),
            ("w_ilift_tp55", {
                "weights": {
                    "ind_limit_cnt": 0.38, "volratio": 0.24,
                    "ind_strength": 0.22, "ind_rank_pct": 0.16,
                },
                "tp2_atr": 5.5,
            }),
            ("tp55", {"tp2_atr": 5.5}),
            ("sent6_ts9_wilift", {
                "sent_min_top": 6, "time_stop": 9,
                "weights": {
                    "ind_limit_cnt": 0.38, "volratio": 0.24,
                    "ind_strength": 0.22, "ind_rank_pct": 0.16,
                },
            }),
        ],
        "second": [
            ("w_ilift", {"weights": {
                "ind_limit_cnt": 0.38, "volratio": 0.24,
                "ind_strength": 0.22, "ind_rank_pct": 0.16,
            }}),
            ("tp55", {"tp2_atr": 5.5}),
            ("w_ilift_atr", {
                "weights": {
                    "ind_limit_cnt": 0.38, "volratio": 0.24,
                    "ind_strength": 0.22, "ind_rank_pct": 0.16,
                },
                "tp2_atr": 5.5,
            }),
            ("sent6_ts9", {"sent_min_top": 6, "time_stop": 9}),
            ("sent6_ts9_wilift", {
                "sent_min_top": 6, "time_stop": 9,
                "weights": {
                    "ind_limit_cnt": 0.38, "volratio": 0.24,
                    "ind_strength": 0.22, "ind_rank_pct": 0.16,
                },
                "tp2_atr": 5.5,
            }),
        ],
        "trend": [
            ("baseline_check", {}),
            ("w_vol_more", {"weights": {
                "mom20": 0.32, "mom60": 0.24, "dist_high": 0.22,
                "volratio": 0.14, "vol20": 0.08,
            }}),
            ("w_vol_more2", {"weights": {
                "mom20": 0.31, "mom60": 0.24, "dist_high": 0.22,
                "volratio": 0.15, "vol20": 0.08,
            }}),
            ("stop20", {"stop_atr": 2.0, "tp1_atr": 2.5, "tp2_atr": 4.5}),
        ],
        "dayvol": [
            ("atr_best", {"stop_atr": 1.3, "tp1_atr": 2.2, "tp2_atr": 4.0}),
            ("atr_14", {"stop_atr": 1.4, "tp1_atr": 2.2, "tp2_atr": 4.0}),
            ("atr_best_tp45", {"stop_atr": 1.3, "tp1_atr": 2.2, "tp2_atr": 4.5}),
            ("stop13_only", {"stop_atr": 1.3}),
            ("tp40_only", {"tp2_atr": 4.0}),
        ],
    }

    accepted: list[dict] = []
    best: dict[str, dict] = {}

    for sid, variants in candidates.items():
        base_spec = STRATEGY_MAP[sid]
        print(f"=== {sid} ===", flush=True)
        t0 = time.monotonic()
        base750 = go(mkt, profile, copy.deepcopy(base_spec), 750)
        base250 = go(mkt, profile, copy.deepcopy(base_spec), 250)
        print(
            f"  baseline 750 ret={base750['ret']:.4f} wr={base750['wr']:.2f} "
            f"dd={base750['dd']:.4f} | 250 ret={base250['ret']:.4f} "
            f"wr={base250['wr']:.2f} dd={base250['dd']:.4f} "
            f"({time.monotonic() - t0:.1f}s)",
            flush=True,
        )
        for name, patch in variants:
            if not patch:
                continue
            spec = copy.deepcopy(base_spec)
            spec.update(patch)
            m750 = go(mkt, profile, spec, 750)
            ok750, msg750 = pareto(base750, m750)
            m250 = go(mkt, profile, spec, 250)
            ok250, msg250 = pareto(base250, m250)
            dual = ok750 and ok250
            print(
                f"  {name:22} 750={msg750} | 250={msg250} "
                f"{'DUAL-OK' if dual else ''}",
                flush=True,
            )
            if dual:
                row = {
                    "sid": sid, "name": name, "patch": patch,
                    "m750": m750, "m250": m250,
                }
                accepted.append(row)
                prev = best.get(sid)
                if prev is None or m750["ret"] > prev["m750"]["ret"]:
                    best[sid] = row

    out = {
        "accepted": accepted,
        "best": best,
        "baselines": {
            sid: {
                "750": go(mkt, profile, copy.deepcopy(STRATEGY_MAP[sid]), 750),
            }
            for sid in candidates
        },
    }
    # don't recompute baselines again - too slow; strip
    out.pop("baselines", None)
    path = ROOT / "data" / "ab_tune8_accept.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"\nwrote {len(accepted)} dual-ok, best={list(best)} -> {path}", flush=True)
    for sid, row in best.items():
        print(
            f"  BEST {sid}/{row['name']}: 750 ret={row['m750']['ret']:.4f} "
            f"wr={row['m750']['wr']:.2f} dd={row['m750']['dd']:.4f}",
            flush=True,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
