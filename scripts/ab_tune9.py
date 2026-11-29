"""Round7 Pareto A/B on current STRATEGY_MAP; dual-window 750+250."""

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

    daban = STRATEGY_MAP["daban"]
    second = STRATEGY_MAP["second"]
    trend = STRATEGY_MAP["trend"]
    dayvol = STRATEGY_MAP["dayvol"]

    candidates = {
        "daban": [
            ("wilift", {"weights": {
                "ind_limit_cnt": 0.38, "volratio": 0.24,
                "ind_strength": 0.22, "ind_rank_pct": 0.16,
            }}),
            ("w_str", {"weights": {
                "ind_limit_cnt": 0.32, "volratio": 0.24,
                "ind_strength": 0.28, "ind_rank_pct": 0.16,
            }}),
            ("tp55", {"tp2_atr": 5.5}),
            ("tp60", {"tp2_atr": 6.0}),
            ("stop20", {"stop_atr": 2.0, "tp1_atr": 2.5, "tp2_atr": 4.5}),
            ("stop18_tp55", {"stop_atr": 1.8, "tp1_atr": 2.4, "tp2_atr": 5.5}),
            ("sent7_ts9", {"sent_min_top": 7}),
            ("sent6_ts10", {"time_stop": 10}),
            ("sent6_ts11", {"time_stop": 11}),
            ("gap06_vr105", {"gap_band": [0.6, 7]}),
            ("gap08_vr105", {"gap_band": [0.8, 7]}),
            ("top2", {"top_n": 2}),
            ("mpi1", {"max_per_industry": 1}),
            ("amt08", {"filters": [
                {"field": "limit_up", "op": "is", "value": True},
                {"field": "amount", "op": ">=", "value": 0.8},
                {"field": "ind_limit_cnt", "op": ">=", "value": 2},
                {"field": "volratio", "op": ">=", "value": 1.05},
            ]}),
            ("vr11", {"filters": [
                {"field": "limit_up", "op": "is", "value": True},
                {"field": "amount", "op": ">=", "value": 0.5},
                {"field": "ind_limit_cnt", "op": ">=", "value": 2},
                {"field": "volratio", "op": ">=", "value": 1.1},
            ]}),
            ("wilift_tp55", {
                "weights": {
                    "ind_limit_cnt": 0.38, "volratio": 0.24,
                    "ind_strength": 0.22, "ind_rank_pct": 0.16,
                },
                "tp2_atr": 5.5,
            }),
        ],
        "second": [
            ("sent6_ts9", {"sent_min_top": 6, "time_stop": 9}),
            ("sent6_ts8", {"sent_min_top": 6, "time_stop": 8}),
            ("sent6_ts10", {"sent_min_top": 6, "time_stop": 10}),
            ("sent6_ts9_stop20", {
                "sent_min_top": 6, "time_stop": 9,
                "stop_atr": 2.0, "tp1_atr": 2.5, "tp2_atr": 5.5,
            }),
            ("sent6_ts9_stop18", {
                "sent_min_top": 6, "time_stop": 9,
                "stop_atr": 1.8, "tp1_atr": 2.4, "tp2_atr": 5.5,
            }),
            ("sent6_ts9_stop25", {
                "sent_min_top": 6, "time_stop": 9,
                "stop_atr": 2.5, "tp1_atr": 3.0, "tp2_atr": 5.5,
            }),
            ("ts8", {"time_stop": 8}),
            ("ts9", {"time_stop": 9}),
            ("sent6", {"sent_min_top": 6}),
            ("top2", {"top_n": 2}),
            ("mpi1", {"max_per_industry": 1}),
            ("gap06", {"gap_band": [0.6, 7]}),
            ("w_more", {"weights": {
                "ind_limit_cnt": 0.42, "volratio": 0.22,
                "ind_strength": 0.20, "ind_rank_pct": 0.16,
            }}),
            ("tp60", {"tp2_atr": 6.0}),
            ("stop20", {"stop_atr": 2.0, "tp1_atr": 2.5, "tp2_atr": 5.5}),
        ],
        "trend": [
            ("top2", {"top_n": 2}),
            ("ts7", {"time_stop": 7}),
            ("ts9", {"time_stop": 9}),
            ("stop20", {"stop_atr": 2.0, "tp1_atr": 2.6, "tp2_atr": 5.0}),
            ("stop25", {"stop_atr": 2.5, "tp1_atr": 3.0, "tp2_atr": 5.0}),
            ("stop18", {"stop_atr": 1.8, "tp1_atr": 2.4, "tp2_atr": 4.5}),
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
            ("w_dd", {"weights": {
                "mom20": 0.32, "mom60": 0.24, "dist_high": 0.23,
                "volratio": 0.13, "vol20": 0.08,
            }}),
            ("w_dh", {"weights": {
                "mom20": 0.32, "mom60": 0.24, "dist_high": 0.24,
                "volratio": 0.13, "vol20": 0.07,
            }}),
            ("top2_stop22", {
                "top_n": 2, "stop_atr": 2.2, "tp1_atr": 2.8, "tp2_atr": 5.0,
            }),
            ("ma100", {"market_ma": 100}),
            ("ma150", {"market_ma": 150}),
        ],
        "dayvol": [
            ("stop135", {"stop_atr": 1.35}),
            ("stop132", {"stop_atr": 1.32}),
            ("stop13_tp38", {"stop_atr": 1.3, "tp2_atr": 3.8}),
            ("stop13_tp40", {"stop_atr": 1.3, "tp2_atr": 4.0}),
            ("stop145", {"stop_atr": 1.45}),
            ("w_amp", {"weights": {
                "mainflow": 0.28, "volratio": 0.34, "amp5": 0.23, "mom20": 0.15,
            }}),
            ("w_mom", {"weights": {
                "mainflow": 0.28, "volratio": 0.34, "amp5": 0.18, "mom20": 0.20,
            }}),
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
            ("net5", {"filters": dayvol["filters"] + [
                {"field": "net5d", "op": ">", "value": 0},
            ]}),
            ("squeeze", {"filters": dayvol["filters"] + [
                {"field": "squeeze", "op": "<=", "value": 90},
            ]}),
            ("main_net", {"filters": dayvol["filters"] + [
                {"field": "main_net", "op": ">", "value": 0},
            ]}),
            ("top3", {"top_n": 3}),
            ("mpi1", {"max_per_industry": 1}),
            ("tp24", {"tp1_atr": 2.4}),
            ("tp25_tp40", {"tp1_atr": 2.5, "tp2_atr": 4.0}),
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
            ok750, msg750 = pareto(base750, m750)
            m250 = go(mkt, profile, spec, 250)
            ok250, msg250 = pareto(base250, m250)
            dual = ok750 and ok250
            mark = " DUAL-OK" if dual else ""
            print(f"  {name:22} 750={msg750} | 250={msg250}{mark}", flush=True)
            if dual:
                row = {
                    "sid": sid, "name": name, "patch": patch,
                    "m750": m750, "m250": m250,
                }
                accepted.append(row)
                prev = best.get(sid)
                if prev is None or m750["ret"] > prev["m750"]["ret"]:
                    best[sid] = row

    out = ROOT / "data" / "ab_tune9_accept.json"
    out.write_text(
        json.dumps({"accepted": accepted, "best": best}, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    print(f"\nwrote {len(accepted)} dual-ok best={list(best)} -> {out}", flush=True)
    for sid, row in best.items():
        print(
            f"  BEST {sid}/{row['name']}: 750 ret={row['m750']['ret']:.4f} "
            f"wr={row['m750']['wr']:.2f} dd={row['m750']['dd']:.4f}",
            flush=True,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
