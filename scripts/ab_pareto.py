"""Round4 Pareto A/B: improve one of ret/wr/dd without hurting the other two."""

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
        "cal": m.get("calmar"),
        "pf": m.get("profit_factor"),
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


def run(mkt, profile, spec: dict, days: int = 750) -> dict:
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
    out: dict = {"baselines": {}, "wins": {}, "all": {}}

    variants = {
        "daban": [
            ("baseline", {}),
            ("w_vol", {"weights": {
                "ind_limit_cnt": 0.28, "volratio": 0.34,
                "ind_strength": 0.22, "ind_rank_pct": 0.16,
            }}),
            ("w_istr", {"weights": {
                "ind_limit_cnt": 0.28, "volratio": 0.24,
                "ind_strength": 0.30, "ind_rank_pct": 0.18,
            }}),
            ("w_rank", {"weights": {
                "ind_limit_cnt": 0.30, "volratio": 0.24,
                "ind_strength": 0.20, "ind_rank_pct": 0.26,
            }}),
            ("vr11", {"filters": STRATEGY_MAP["daban"]["filters"] + [
                {"field": "volratio", "op": ">=", "value": 1.1},
            ]}),
            ("vr12", {"filters": STRATEGY_MAP["daban"]["filters"] + [
                {"field": "volratio", "op": ">=", "value": 1.2},
            ]}),
            ("amt08", {"filters": [
                {"field": "limit_up", "op": "is", "value": True},
                {"field": "amount", "op": ">=", "value": 0.8},
                {"field": "ind_limit_cnt", "op": ">=", "value": 2},
            ]}),
            ("ts6", {"time_stop": 6}),
            ("ts8", {"time_stop": 8}),
            ("stop18", {"stop_atr": 1.8}),
            ("stop22", {"stop_atr": 2.2}),
            ("tp_hi", {"tp1_atr": 2.5, "tp2_atr": 4.5}),
            ("tp_lo", {"tp1_atr": 1.5, "tp2_atr": 3.2}),
            ("gap07_7", {"gap_band": [0.7, 7]}),
            ("gap1_75", {"gap_band": [1, 7.5]}),
            ("gap12_7", {"gap_band": [1.2, 7]}),
            ("top4", {"top_n": 4}),
            ("stop18_tp_hi", {"stop_atr": 1.8, "tp1_atr": 2.5, "tp2_atr": 4.5}),
            ("w_vol_ts8", {
                "time_stop": 8,
                "weights": {
                    "ind_limit_cnt": 0.28, "volratio": 0.34,
                    "ind_strength": 0.22, "ind_rank_pct": 0.16,
                },
            }),
        ],
        "second": [
            ("baseline", {}),
            ("w_vol", {"weights": {
                "ind_limit_cnt": 0.28, "volratio": 0.34,
                "ind_strength": 0.22, "ind_rank_pct": 0.16,
            }}),
            ("w_istr", {"weights": {
                "ind_limit_cnt": 0.28, "volratio": 0.24,
                "ind_strength": 0.30, "ind_rank_pct": 0.18,
            }}),
            ("vr11", {"filters": STRATEGY_MAP["second"]["filters"] + [
                {"field": "volratio", "op": ">=", "value": 1.1},
            ]}),
            ("vr12", {"filters": STRATEGY_MAP["second"]["filters"] + [
                {"field": "volratio", "op": ">=", "value": 1.2},
            ]}),
            ("amt08", {"filters": [
                {"field": "limit_up", "op": "is", "value": True},
                {"field": "amount", "op": ">=", "value": 0.8},
                {"field": "ind_limit_cnt", "op": ">=", "value": 2},
            ]}),
            ("ts6", {"time_stop": 6}),
            ("ts8", {"time_stop": 8}),
            ("stop18", {"stop_atr": 1.8}),
            ("stop22", {"stop_atr": 2.2}),
            ("tp_hi", {"tp1_atr": 2.5, "tp2_atr": 4.5}),
            ("gap07_7", {"gap_band": [0.7, 7]}),
            ("gap12_7", {"gap_band": [1.2, 7]}),
            ("top4", {"top_n": 4}),
            ("stop18_tp_hi", {"stop_atr": 1.8, "tp1_atr": 2.5, "tp2_atr": 4.5}),
        ],
        "trend": [
            ("baseline", {}),
            ("ts7", {"time_stop": 7}),
            ("ts9", {"time_stop": 9}),
            ("mom60_40", {"filters": [
                {"field": "mom5", "op": "<=", "value": 12},
                {"field": "mom60", "op": "<=", "value": 40},
                {"field": "volratio", "op": ">=", "value": 1.3},
                {"field": "mom20", "op": ">=", "value": 8},
                {"field": "above_ma20", "op": "is", "value": True},
            ]}),
            ("mom5_11", {"filters": [
                {"field": "mom5", "op": "<=", "value": 11},
                {"field": "mom60", "op": "<=", "value": 45},
                {"field": "volratio", "op": ">=", "value": 1.3},
                {"field": "mom20", "op": ">=", "value": 8},
                {"field": "above_ma20", "op": "is", "value": True},
            ]}),
            ("vr14", {"filters": [
                {"field": "mom5", "op": "<=", "value": 12},
                {"field": "mom60", "op": "<=", "value": 45},
                {"field": "volratio", "op": ">=", "value": 1.4},
                {"field": "mom20", "op": ">=", "value": 8},
                {"field": "above_ma20", "op": "is", "value": True},
            ]}),
            ("mom20_10", {"filters": [
                {"field": "mom5", "op": "<=", "value": 12},
                {"field": "mom60", "op": "<=", "value": 45},
                {"field": "volratio", "op": ">=", "value": 1.3},
                {"field": "mom20", "op": ">=", "value": 10},
                {"field": "above_ma20", "op": "is", "value": True},
            ]}),
            ("stop20", {"stop_atr": 2.0}),
            ("stop25", {"stop_atr": 2.5}),
            ("tp_hi", {"tp1_atr": 2.8, "tp2_atr": 4.5}),
            ("w_mom20", {"weights": {
                "mom20": 0.40, "mom60": 0.22, "dist_high": 0.20,
                "volratio": 0.12, "vol20": 0.06,
            }}),
            ("w_vol", {"weights": {
                "mom20": 0.30, "mom60": 0.22, "dist_high": 0.20,
                "volratio": 0.20, "vol20": 0.08,
            }}),
            ("top2", {"top_n": 2}),
            ("top4", {"top_n": 4}),
            ("dist_hi", {"filters": STRATEGY_MAP["trend"]["filters"] + [
                {"field": "dist_high", "op": ">=", "value": -8},
            ]}),
            ("stop20_tp_hi", {"stop_atr": 2.0, "tp1_atr": 2.8, "tp2_atr": 4.5}),
            ("ts7_stop20", {"time_stop": 7, "stop_atr": 2.0}),
        ],
        "dayvol": [
            ("baseline", {}),
            ("amp32", {"filters": [
                {"field": "amp5", "op": ">=", "value": 3.2},
                {"field": "amp5", "op": "<=", "value": 10},
                {"field": "amount", "op": ">=", "value": 0.8},
                {"field": "change_pct", "op": "<", "value": 0},
                {"field": "change_pct", "op": ">=", "value": -6},
                {"field": "volratio", "op": ">=", "value": 1.2},
                {"field": "mainflow", "op": ">", "value": 0},
                {"field": "above_ma20", "op": "is", "value": True},
                {"field": "limit_up", "op": "is", "value": False},
            ]}),
            ("amp28", {"filters": [
                {"field": "amp5", "op": ">=", "value": 2.8},
                {"field": "amp5", "op": "<=", "value": 10},
                {"field": "amount", "op": ">=", "value": 0.8},
                {"field": "change_pct", "op": "<", "value": 0},
                {"field": "change_pct", "op": ">=", "value": -6},
                {"field": "volratio", "op": ">=", "value": 1.2},
                {"field": "mainflow", "op": ">", "value": 0},
                {"field": "above_ma20", "op": "is", "value": True},
                {"field": "limit_up", "op": "is", "value": False},
            ]}),
            ("amt09", {"filters": [
                {"field": "amp5", "op": ">=", "value": 3.0},
                {"field": "amp5", "op": "<=", "value": 10},
                {"field": "amount", "op": ">=", "value": 0.9},
                {"field": "change_pct", "op": "<", "value": 0},
                {"field": "change_pct", "op": ">=", "value": -6},
                {"field": "volratio", "op": ">=", "value": 1.2},
                {"field": "mainflow", "op": ">", "value": 0},
                {"field": "above_ma20", "op": "is", "value": True},
                {"field": "limit_up", "op": "is", "value": False},
            ]}),
            ("vr13", {"filters": [
                {"field": "amp5", "op": ">=", "value": 3.0},
                {"field": "amp5", "op": "<=", "value": 10},
                {"field": "amount", "op": ">=", "value": 0.8},
                {"field": "change_pct", "op": "<", "value": 0},
                {"field": "change_pct", "op": ">=", "value": -6},
                {"field": "volratio", "op": ">=", "value": 1.3},
                {"field": "mainflow", "op": ">", "value": 0},
                {"field": "above_ma20", "op": "is", "value": True},
                {"field": "limit_up", "op": "is", "value": False},
            ]}),
            ("chg55", {"filters": [
                {"field": "amp5", "op": ">=", "value": 3.0},
                {"field": "amp5", "op": "<=", "value": 10},
                {"field": "amount", "op": ">=", "value": 0.8},
                {"field": "change_pct", "op": "<", "value": 0},
                {"field": "change_pct", "op": ">=", "value": -5.5},
                {"field": "volratio", "op": ">=", "value": 1.2},
                {"field": "mainflow", "op": ">", "value": 0},
                {"field": "above_ma20", "op": "is", "value": True},
                {"field": "limit_up", "op": "is", "value": False},
            ]}),
            ("amp_hi9", {"filters": [
                {"field": "amp5", "op": ">=", "value": 3.0},
                {"field": "amp5", "op": "<=", "value": 9},
                {"field": "amount", "op": ">=", "value": 0.8},
                {"field": "change_pct", "op": "<", "value": 0},
                {"field": "change_pct", "op": ">=", "value": -6},
                {"field": "volratio", "op": ">=", "value": 1.2},
                {"field": "mainflow", "op": ">", "value": 0},
                {"field": "above_ma20", "op": "is", "value": True},
                {"field": "limit_up", "op": "is", "value": False},
            ]}),
            ("stop17", {"stop_atr": 1.7}),
            ("stop13", {"stop_atr": 1.3}),
            ("tp_hi", {"tp1_atr": 2.3, "tp2_atr": 4.0}),
            ("tp_lo", {"tp1_atr": 1.7, "tp2_atr": 3.2}),
            ("w_flow", {"weights": {
                "mainflow": 0.42, "volratio": 0.28, "amp5": 0.18, "mom20": 0.12,
            }}),
            ("w_vol", {"weights": {
                "mainflow": 0.30, "volratio": 0.38, "amp5": 0.20, "mom20": 0.12,
            }}),
            ("top1", {"top_n": 1}),
            ("mpi1", {"max_per_industry": 1}),
            ("gap_off", {"gap_gate": False}),
            ("ma90", {"market_ma": 90}),
            ("stop17_tp_hi", {"stop_atr": 1.7, "tp1_atr": 2.3, "tp2_atr": 4.0}),
            ("amp32_vr13", {"filters": [
                {"field": "amp5", "op": ">=", "value": 3.2},
                {"field": "amp5", "op": "<=", "value": 10},
                {"field": "amount", "op": ">=", "value": 0.8},
                {"field": "change_pct", "op": "<", "value": 0},
                {"field": "change_pct", "op": ">=", "value": -6},
                {"field": "volratio", "op": ">=", "value": 1.3},
                {"field": "mainflow", "op": ">", "value": 0},
                {"field": "above_ma20", "op": "is", "value": True},
                {"field": "limit_up", "op": "is", "value": False},
            ]}),
        ],
    }

    for sid, items in variants.items():
        base_spec = STRATEGY_MAP[sid]
        print(f"\n===== {sid} =====", flush=True)
        base_m = None
        rows: dict = {}
        wins: list[str] = []
        for name, patch in items:
            spec = copy.deepcopy(base_spec)
            spec.update(patch)
            t0 = time.monotonic()
            m = run(mkt, profile, spec, 750)
            rows[name] = m
            mark = ""
            elapsed = time.monotonic() - t0
            if name == "baseline":
                base_m = m
                mark = " BASE"
            elif base_m is not None and dominates(m, base_m):
                wins.append(name)
                mark = " **PARETO**"
            print(f"  {name:16} {fmt(m)} {elapsed:4.1f}s{mark}", flush=True)
        out["baselines"][sid] = base_m
        out["wins"][sid] = wins
        out["all"][sid] = rows
        print(f"  -> Pareto wins: {wins or ['(none)']}", flush=True)

    path = ROOT / "data" / "ab_pareto.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nWrote {path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
