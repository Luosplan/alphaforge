"""Round11: stack near-misses from r10 (750 winner x 250 helper)."""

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


def lift_ok(base: dict, cand: dict) -> tuple[bool, str]:
    dr = cand["ret"] - base["ret"]
    dw = cand["wr"] - base["wr"]
    dd = cand["dd"] - base["dd"]
    if dr <= EPS:
        return False, f"no-ret dret={dr:+.4f} dwr={dw:+.2f} ddd={dd:+.4f}"
    if dw < -EPS or dd < -EPS:
        return False, f"hurt dret={dr:+.4f} dwr={dw:+.2f} ddd={dd:+.4f}"
    parts = ["ret+"]
    if dw > EPS:
        parts.append("wr+")
    if dd > EPS:
        parts.append("dd+")
    return True, "LIFT:" + ",".join(parts) + f" dret={dr:+.4f} dwr={dw:+.2f} ddd={dd:+.4f}"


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
            ("tp2_65", {"tp2_atr": 6.5}),
            ("tp2_7", {"tp2_atr": 7.0}),
            ("stop21", {"stop_atr": 2.1}),
            ("stop215", {"stop_atr": 2.15}),
            ("stop21_tp65", {"stop_atr": 2.1, "tp2_atr": 6.5}),
            ("tp1_27", {"tp1_atr": 2.7, "tp2_atr": 6.0}),
            ("mpi1", {"max_per_industry": 1}),
            ("top4", {"top_n": 4}),
            ("pool13", {"pool_limit_max": 3}),
            ("w_str28", {"weights": {
                "ind_limit_cnt": 0.28, "volratio": 0.24,
                "ind_strength": 0.30, "ind_rank_pct": 0.18,
            }}),
            ("w_vr26", {"weights": {
                "ind_limit_cnt": 0.28, "volratio": 0.26,
                "ind_strength": 0.28, "ind_rank_pct": 0.18,
            }}),
            ("vr103", {"filters": [
                {"field": "limit_up", "op": "is", "value": True},
                {"field": "amount", "op": ">=", "value": 0.5},
                {"field": "ind_limit_cnt", "op": ">=", "value": 2},
                {"field": "volratio", "op": ">=", "value": 1.03},
            ]}),
            ("gap06", {"gap_band": [0.6, 7]}),
            ("gap05_75", {"gap_band": [0.5, 7.5]}),
            ("amt045", {"filters": [
                {"field": "limit_up", "op": "is", "value": True},
                {"field": "amount", "op": ">=", "value": 0.45},
                {"field": "ind_limit_cnt", "op": ">=", "value": 2},
                {"field": "volratio", "op": ">=", "value": 1.05},
            ]}),
        ],
        "second": [
            ("w_str24", {"weights": {
                "ind_limit_cnt": 0.36, "volratio": 0.24,
                "ind_strength": 0.24, "ind_rank_pct": 0.16,
            }}),
            ("w_str26", {"weights": {
                "ind_limit_cnt": 0.34, "volratio": 0.24,
                "ind_strength": 0.26, "ind_rank_pct": 0.16,
            }}),
            ("w_str28", {"weights": {
                "ind_limit_cnt": 0.34, "volratio": 0.22,
                "ind_strength": 0.28, "ind_rank_pct": 0.16,
            }}),
            ("w_str_stop21", {
                "weights": {
                    "ind_limit_cnt": 0.34, "volratio": 0.22,
                    "ind_strength": 0.28, "ind_rank_pct": 0.16,
                },
                "stop_atr": 2.1,
            }),
            ("w_str_stop20", {
                "weights": {
                    "ind_limit_cnt": 0.34, "volratio": 0.22,
                    "ind_strength": 0.28, "ind_rank_pct": 0.16,
                },
                "stop_atr": 2.0, "tp1_atr": 2.5, "tp2_atr": 6.0,
            }),
            ("ts11_stop20", {
                "time_stop": 11, "stop_atr": 2.0, "tp1_atr": 2.5, "tp2_atr": 6.0,
            }),
            ("ts11_stop21", {"time_stop": 11, "stop_atr": 2.1}),
            ("ts11_w24", {
                "time_stop": 11,
                "weights": {
                    "ind_limit_cnt": 0.36, "volratio": 0.24,
                    "ind_strength": 0.24, "ind_rank_pct": 0.16,
                },
            }),
            ("tp2_65", {"tp2_atr": 6.5}),
            ("tp2_7", {"tp2_atr": 7.0}),
            ("stop21", {"stop_atr": 2.1}),
            ("mpi1", {"max_per_industry": 1}),
            ("top2", {"top_n": 2}),
            ("top4", {"top_n": 4}),
            ("w_vr26", {"weights": {
                "ind_limit_cnt": 0.36, "volratio": 0.26,
                "ind_strength": 0.22, "ind_rank_pct": 0.16,
            }}),
        ],
        "trend": [
            ("mom5_115_stop20", {
                "stop_atr": 2.0,
                "filters": [
                    {"field": "mom5", "op": "<=", "value": 11.5},
                    {"field": "mom60", "op": "<=", "value": 45},
                    {"field": "volratio", "op": ">=", "value": 1.3},
                    {"field": "mom20", "op": ">=", "value": 8},
                    {"field": "above_ma20", "op": "is", "value": True},
                ],
            }),
            ("mom5_115_stop18", {
                "stop_atr": 1.8,
                "filters": [
                    {"field": "mom5", "op": "<=", "value": 11.5},
                    {"field": "mom60", "op": "<=", "value": 45},
                    {"field": "volratio", "op": ">=", "value": 1.3},
                    {"field": "mom20", "op": ">=", "value": 8},
                    {"field": "above_ma20", "op": "is", "value": True},
                ],
            }),
            ("mom5_11", {"filters": [
                {"field": "mom5", "op": "<=", "value": 11},
                {"field": "mom60", "op": "<=", "value": 45},
                {"field": "volratio", "op": ">=", "value": 1.3},
                {"field": "mom20", "op": ">=", "value": 8},
                {"field": "above_ma20", "op": "is", "value": True},
            ]}),
            ("mom5_11_stop20", {
                "stop_atr": 2.0,
                "filters": [
                    {"field": "mom5", "op": "<=", "value": 11},
                    {"field": "mom60", "op": "<=", "value": 45},
                    {"field": "volratio", "op": ">=", "value": 1.3},
                    {"field": "mom20", "op": ">=", "value": 8},
                    {"field": "above_ma20", "op": "is", "value": True},
                ],
            }),
            ("vr125", {"filters": [
                {"field": "mom5", "op": "<=", "value": 12},
                {"field": "mom60", "op": "<=", "value": 45},
                {"field": "volratio", "op": ">=", "value": 1.25},
                {"field": "mom20", "op": ">=", "value": 8},
                {"field": "above_ma20", "op": "is", "value": True},
            ]}),
            ("mom20_7", {"filters": [
                {"field": "mom5", "op": "<=", "value": 12},
                {"field": "mom60", "op": "<=", "value": 45},
                {"field": "volratio", "op": ">=", "value": 1.3},
                {"field": "mom20", "op": ">=", "value": 7},
                {"field": "above_ma20", "op": "is", "value": True},
            ]}),
            ("tp2_55", {"tp2_atr": 5.5}),
            ("tp2_6", {"tp2_atr": 6.0}),
            ("stop20", {"stop_atr": 2.0}),
            ("stop21", {"stop_atr": 2.1}),
            ("w_mom35", {"weights": {
                "mom20": 0.35, "mom60": 0.25, "dist_high": 0.20,
                "volratio": 0.13, "vol20": 0.07,
            }}),
            ("ts7", {"time_stop": 7}),
            ("ts10", {"time_stop": 10}),
            ("top4", {"top_n": 4}),
        ],
        "dayvol": [
            ("gapoff_s12", {"gap_gate": False, "stop_atr": 1.2}),
            ("gapoff_s115", {"gap_gate": False, "stop_atr": 1.15}),
            ("gapoff_s125", {"gap_gate": False, "stop_atr": 1.25}),
            ("gapoff_tp25", {"gap_gate": False, "tp1_atr": 2.5}),
            ("gapoff_s12_tp25", {"gap_gate": False, "stop_atr": 1.2, "tp1_atr": 2.5}),
            ("gapoff_tp40", {"gap_gate": False, "tp2_atr": 4.0}),
            ("s128", {"stop_atr": 1.28}),
            ("s135", {"stop_atr": 1.35}),
            ("tp1_23", {"tp1_atr": 2.3}),
            ("tp1_24", {"tp1_atr": 2.4}),
            ("tp2_38", {"tp2_atr": 3.8}),
            ("amp25", {"filters": [
                {"field": "amp5", "op": ">=", "value": 2.5},
                {"field": "amp5", "op": "<=", "value": 10},
                {"field": "amount", "op": ">=", "value": 0.8},
                {"field": "change_pct", "op": "<", "value": 0},
                {"field": "change_pct", "op": ">=", "value": -6},
                {"field": "volratio", "op": ">=", "value": 1.2},
                {"field": "mainflow", "op": ">", "value": 0},
                {"field": "above_ma20", "op": "is", "value": True},
                {"field": "limit_up", "op": "is", "value": False},
            ]}),
            ("amp25_s12", {
                "stop_atr": 1.2,
                "filters": [
                    {"field": "amp5", "op": ">=", "value": 2.5},
                    {"field": "amp5", "op": "<=", "value": 10},
                    {"field": "amount", "op": ">=", "value": 0.8},
                    {"field": "change_pct", "op": "<", "value": 0},
                    {"field": "change_pct", "op": ">=", "value": -6},
                    {"field": "volratio", "op": ">=", "value": 1.2},
                    {"field": "mainflow", "op": ">", "value": 0},
                    {"field": "above_ma20", "op": "is", "value": True},
                    {"field": "limit_up", "op": "is", "value": False},
                ],
            }),
            ("vr115", {"filters": [
                {"field": "amp5", "op": ">=", "value": 3.0},
                {"field": "amp5", "op": "<=", "value": 10},
                {"field": "amount", "op": ">=", "value": 0.8},
                {"field": "change_pct", "op": "<", "value": 0},
                {"field": "change_pct", "op": ">=", "value": -6},
                {"field": "volratio", "op": ">=", "value": 1.15},
                {"field": "mainflow", "op": ">", "value": 0},
                {"field": "above_ma20", "op": "is", "value": True},
                {"field": "limit_up", "op": "is", "value": False},
            ]}),
            ("top3", {"top_n": 3}),
            ("ma50", {"market_ma": 50}),
            ("ma80", {"market_ma": 80}),
            ("w_vr38", {"weights": {
                "mainflow": 0.28, "volratio": 0.38, "amp5": 0.19, "mom20": 0.15,
            }}),
            ("gapoff_amp25_s12", {
                "gap_gate": False, "stop_atr": 1.2,
                "filters": [
                    {"field": "amp5", "op": ">=", "value": 2.5},
                    {"field": "amp5", "op": "<=", "value": 10},
                    {"field": "amount", "op": ">=", "value": 0.8},
                    {"field": "change_pct", "op": "<", "value": 0},
                    {"field": "change_pct", "op": ">=", "value": -6},
                    {"field": "volratio", "op": ">=", "value": 1.2},
                    {"field": "mainflow", "op": ">", "value": 0},
                    {"field": "above_ma20", "op": "is", "value": True},
                    {"field": "limit_up", "op": "is", "value": False},
                ],
            }),
        ],
    }

    accepted: list[dict] = []
    best: dict[str, dict] = {}
    near: list[dict] = []

    for sid, variants in candidates.items():
        base_spec = STRATEGY_MAP[sid]
        print(f"=== {sid} ===", flush=True)
        t0 = time.monotonic()
        base750 = go(mkt, profile, copy.deepcopy(base_spec), 750)
        base250 = go(mkt, profile, copy.deepcopy(base_spec), 250)
        print(
            f"  base 750 ret={base750['ret']:.4f} wr={base750['wr']:.2f} "
            f"dd={base750['dd']:.4f} n={base750['n']} | "
            f"250 ret={base250['ret']:.4f} wr={base250['wr']:.2f} "
            f"dd={base250['dd']:.4f} ({time.monotonic() - t0:.1f}s)",
            flush=True,
        )
        for name, patch in variants:
            spec = copy.deepcopy(base_spec)
            spec.update(patch)
            m750 = go(mkt, profile, spec, 750)
            ok750, msg750 = lift_ok(base750, m750)
            m250 = go(mkt, profile, spec, 250)
            ok250, msg250 = lift_ok(base250, m250)
            flat250 = (
                abs(m250["ret"] - base250["ret"]) <= EPS
                and m250["wr"] + EPS >= base250["wr"]
                and m250["dd"] + EPS >= base250["dd"]
            )
            soft250 = (
                m250["ret"] + 0.005 + EPS >= base250["ret"]
                and m250["wr"] + EPS >= base250["wr"]
                and m250["dd"] + EPS >= base250["dd"]
            )
            dual = ok750 and (ok250 or flat250)
            tag = " DUAL-OK" if dual else (" SOFT" if ok750 and soft250 else "")
            print(f"  {name:22} 750={msg750} | 250={msg250}{tag}", flush=True)
            row = {"sid": sid, "name": name, "patch": patch, "m750": m750, "m250": m250}
            if dual:
                accepted.append(row)
                prev = best.get(sid)
                if prev is None or m750["ret"] > prev["m750"]["ret"]:
                    best[sid] = row
            elif ok750 and soft250:
                near.append(row)

    out = ROOT / "data" / "ab_tune11_accept.json"
    out.write_text(
        json.dumps(
            {"accepted": accepted, "best": best, "near": near},
            ensure_ascii=False, indent=2, default=str,
        ),
        encoding="utf-8",
    )
    print(f"\nwrote {len(accepted)} dual-ok {len(near)} soft best={list(best)} -> {out}", flush=True)
    for sid, row in best.items():
        print(
            f"  BEST {sid}/{row['name']}: 750 ret={row['m750']['ret']:.4f} "
            f"wr={row['m750']['wr']:.2f} dd={row['m750']['dd']:.4f}",
            flush=True,
        )
    for row in near:
        print(
            f"  NEAR {row['sid']}/{row['name']}: 750 ret={row['m750']['ret']:.4f} "
            f"250 ret={row['m250']['ret']:.4f}",
            flush=True,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
