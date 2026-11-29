"""Confirm Pareto winners on 750+250 and test combinations."""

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
    m = rep.get("metrics") or {}
    return {
        "ret": float(m.get("total_return") or 0),
        "wr": float(m.get("win_rate") or 0),
        "dd": float(m.get("max_drawdown") or 0),
        "n": m.get("closed_count"),
    }


def dominates(cand: dict, base: dict) -> bool:
    ge = (
        cand["ret"] + EPS >= base["ret"]
        and cand["wr"] + EPS >= base["wr"]
        and cand["dd"] + EPS >= base["dd"]
    )
    if not ge:
        return False
    return (
        cand["ret"] > base["ret"] + EPS
        or cand["wr"] > base["wr"] + EPS
        or cand["dd"] > base["dd"] + EPS
    )


def run(mkt, profile, spec: dict, days: int) -> dict:
    from alphaforge_engine import backtest as bt
    return metrics(bt.run_backtest(
        mkt, spec, days=days, max_codes=600, capital=1_000_000.0, profile=profile,
    ))


def fmt(m: dict) -> str:
    return f"ret={m['ret']:+.4f} wr={m['wr']:.2f} dd={m['dd']:+.4f} n={m['n']}"


def main() -> int:
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_api.deps import store

    reset_market()
    mkt = get_market()
    profile = store().profile()

    suites = {
        "daban": [
            ("baseline", {}),
            ("ts8", {"time_stop": 8}),
            ("gap07_7", {"gap_band": [0.7, 7]}),
            ("gap07_ts8", {"gap_band": [0.7, 7], "time_stop": 8}),
            ("gap08_7", {"gap_band": [0.8, 7]}),
            ("gap09_7", {"gap_band": [0.9, 7]}),
        ],
        "second": [
            ("baseline", {}),
            ("w_vol", {"weights": {
                "ind_limit_cnt": 0.28, "volratio": 0.34,
                "ind_strength": 0.22, "ind_rank_pct": 0.16,
            }}),
            ("gap07_7", {"gap_band": [0.7, 7]}),
            ("top4", {"top_n": 4}),
            ("gap07_w_vol", {
                "gap_band": [0.7, 7],
                "weights": {
                    "ind_limit_cnt": 0.28, "volratio": 0.34,
                    "ind_strength": 0.22, "ind_rank_pct": 0.16,
                },
            }),
            ("gap07_top4", {"gap_band": [0.7, 7], "top_n": 4}),
            ("w_vol_top4", {
                "top_n": 4,
                "weights": {
                    "ind_limit_cnt": 0.28, "volratio": 0.34,
                    "ind_strength": 0.22, "ind_rank_pct": 0.16,
                },
            }),
            ("gap07_w_vol_top4", {
                "gap_band": [0.7, 7], "top_n": 4,
                "weights": {
                    "ind_limit_cnt": 0.28, "volratio": 0.34,
                    "ind_strength": 0.22, "ind_rank_pct": 0.16,
                },
            }),
            ("gap08_7", {"gap_band": [0.8, 7]}),
            ("gap09_7", {"gap_band": [0.9, 7]}),
        ],
        "dayvol": [
            ("baseline", {}),
            ("stop13", {"stop_atr": 1.3}),
            ("tp_hi", {"tp1_atr": 2.3, "tp2_atr": 4.0}),
            ("gap_off", {"gap_gate": False}),
            ("stop13_tp_hi", {"stop_atr": 1.3, "tp1_atr": 2.3, "tp2_atr": 4.0}),
            ("gap_off_stop13", {"gap_gate": False, "stop_atr": 1.3}),
            ("gap_off_tp_hi", {"gap_gate": False, "tp1_atr": 2.3, "tp2_atr": 4.0}),
            ("all3", {
                "gap_gate": False, "stop_atr": 1.3,
                "tp1_atr": 2.3, "tp2_atr": 4.0,
            }),
        ],
    }

    summary: dict = {}
    for sid, items in suites.items():
        print(f"\n===== {sid} =====", flush=True)
        summary[sid] = {}
        bases = {}
        for days in (750, 250):
            print(f"  -- days {days} --", flush=True)
            base_m = None
            dual_ok = []
            for name, patch in items:
                spec = copy.deepcopy(STRATEGY_MAP[sid])
                spec.update(patch)
                t0 = time.monotonic()
                m = run(mkt, profile, spec, days)
                elapsed = time.monotonic() - t0
                mark = ""
                if name == "baseline":
                    base_m = m
                    bases[days] = m
                    mark = " BASE"
                elif base_m is not None and dominates(m, base_m):
                    dual_ok.append(name)
                    mark = " **PARETO**"
                print(f"  {name:18} {fmt(m)} {elapsed:4.1f}s{mark}", flush=True)
                summary[sid].setdefault(name, {})[str(days)] = {
                    **m, "pareto": bool(mark.strip().endswith("PARETO") or mark == " BASE"),
                }
            print(f"  Pareto@{days}: {dual_ok or ['(none)']}", flush=True)

        both = []
        for name in summary[sid]:
            if name == "baseline":
                continue
            a = summary[sid][name].get("750")
            b = summary[sid][name].get("250")
            if not a or not b:
                continue
            if dominates(a, bases[750]) and dominates(b, bases[250]):
                both.append(name)
        print(f"  BOTH windows: {both or ['(none)']}", flush=True)
        summary[sid]["_both"] = both

    path = ROOT / "data" / "ab_pareto2.json"
    path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nWrote {path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
