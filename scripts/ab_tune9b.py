"""second: close the 0.26pp dd gap on sent6_ts10; also daban tp65 if bounds allow."""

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


def metrics(rep):
    m = rep["metrics"]
    return {
        "ret": float(m["total_return"]), "wr": float(m["win_rate"]),
        "dd": float(m["max_drawdown"]), "cal": m.get("calmar"),
        "pf": m.get("profit_factor"), "n": m.get("closed_count"),
        "ann": m.get("annual_return"),
    }


def pareto(base, cand):
    dr, dw, dd = cand["ret"] - base["ret"], cand["wr"] - base["wr"], cand["dd"] - base["dd"]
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


def go(mkt, profile, spec, days):
    from alphaforge_engine import backtest as bt
    return metrics(bt.run_backtest(
        mkt, spec, days=days, max_codes=600, capital=1_000_000.0, profile=profile,
    ))


def main():
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_api.deps import store

    reset_market()
    mkt = get_market()
    profile = store().profile()
    accepted = []
    best = {}

    # Apply pending daban tp60 into local base for stacking tests
    daban = copy.deepcopy(STRATEGY_MAP["daban"])
    daban["tp2_atr"] = 6.0
    second = STRATEGY_MAP["second"]
    dayvol = copy.deepcopy(STRATEGY_MAP["dayvol"])
    dayvol["stop_atr"] = 1.45

    suites = {
        "daban": (daban, [
            ("tp65", {"tp2_atr": 6.5}),
            ("tp70", {"tp2_atr": 7.0}),
            ("stop20_tp60", {"stop_atr": 2.0, "tp1_atr": 2.5, "tp2_atr": 6.0}),
            ("wilift_tp60", {
                "weights": {
                    "ind_limit_cnt": 0.38, "volratio": 0.24,
                    "ind_strength": 0.22, "ind_rank_pct": 0.16,
                },
            }),
            ("top2_tp60", {"top_n": 2}),
        ]),
        "second": (second, [
            ("sent6_ts10", {"sent_min_top": 6, "time_stop": 10}),
            ("sent6_ts10_s22", {
                "sent_min_top": 6, "time_stop": 10,
                "stop_atr": 2.2, "tp1_atr": 2.6, "tp2_atr": 5.5,
            }),
            ("sent6_ts10_s24", {
                "sent_min_top": 6, "time_stop": 10,
                "stop_atr": 2.4, "tp1_atr": 2.8, "tp2_atr": 5.5,
            }),
            ("sent6_ts10_s26", {
                "sent_min_top": 6, "time_stop": 10,
                "stop_atr": 2.6, "tp1_atr": 3.0, "tp2_atr": 5.5,
            }),
            ("sent6_ts10_s28", {
                "sent_min_top": 6, "time_stop": 10,
                "stop_atr": 2.8, "tp1_atr": 3.2, "tp2_atr": 5.5,
            }),
            ("sent6_ts10_tp60", {
                "sent_min_top": 6, "time_stop": 10, "tp2_atr": 6.0,
            }),
            ("sent6_ts10_s22_tp60", {
                "sent_min_top": 6, "time_stop": 10,
                "stop_atr": 2.2, "tp1_atr": 2.6, "tp2_atr": 6.0,
            }),
            ("sent6_ts11", {"sent_min_top": 6, "time_stop": 11}),
            ("sent6_ts10_mpi1", {
                "sent_min_top": 6, "time_stop": 10, "max_per_industry": 1,
            }),
            ("sent6_ts10_top2", {
                "sent_min_top": 6, "time_stop": 10, "top_n": 2,
            }),
        ]),
        "dayvol": (dayvol, [
            ("stop145_tp40", {"tp2_atr": 4.0}),
            ("stop145_tp24", {"tp1_atr": 2.4}),
            ("stop145_wvol", {"weights": {
                "mainflow": 0.28, "volratio": 0.37, "amp5": 0.20, "mom20": 0.15,
            }}),
            ("stop14", {"stop_atr": 1.4}),
            ("stop142", {"stop_atr": 1.42}),
        ]),
    }

    for sid, (base_spec, variants) in suites.items():
        print(f"=== {sid} ===", flush=True)
        base750 = go(mkt, profile, copy.deepcopy(base_spec), 750)
        base250 = go(mkt, profile, copy.deepcopy(base_spec), 250)
        print(
            f"  base 750 ret={base750['ret']:.4f} wr={base750['wr']:.2f} "
            f"dd={base750['dd']:.4f} | 250 ret={base250['ret']:.4f} "
            f"wr={base250['wr']:.2f} dd={base250['dd']:.4f}",
            flush=True,
        )
        for name, patch in variants:
            spec = copy.deepcopy(base_spec)
            spec.update(patch)
            m750 = go(mkt, profile, spec, 750)
            ok750, msg750 = pareto(base750, m750)
            m250 = go(mkt, profile, spec, 250)
            ok250, msg250 = pareto(base250, m250)
            dual = ok750 and ok250
            print(
                f"  {name:24} 750={msg750} | 250={msg250}"
                f"{' DUAL-OK' if dual else ''}",
                flush=True,
            )
            if dual:
                row = {"sid": sid, "name": name, "patch": patch,
                       "m750": m750, "m250": m250}
                accepted.append(row)
                if sid not in best or m750["ret"] > best[sid]["m750"]["ret"]:
                    best[sid] = row

    path = ROOT / "data" / "ab_tune9b_accept.json"
    path.write_text(
        json.dumps({"accepted": accepted, "best": best}, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    print(f"wrote {len(accepted)} -> {path} best={list(best)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
