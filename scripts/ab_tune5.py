"""Round4 Pareto A/B: improve >=1 of {ret, wr, dd}, none worse."""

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
        "ann": m.get("annual_return"),
        "cal": m.get("calmar"),
        "pf": m.get("profit_factor"),
        "n": m.get("closed_count"),
    }


def pareto(base: dict, cand: dict) -> tuple[str, float, float, float]:
    d_ret = cand["ret"] - base["ret"]
    d_wr = cand["wr"] - base["wr"]
    d_dd = cand["dd"] - base["dd"]
    worse = (d_ret < -EPS) or (d_wr < -EPS) or (d_dd < -EPS)
    better = (d_ret > EPS) or (d_wr > EPS) or (d_dd > EPS)
    if worse or not better:
        return "reject", d_ret, d_wr, d_dd
    parts = []
    if d_ret > EPS:
        parts.append("ret+")
    if d_wr > EPS:
        parts.append("wr+")
    if d_dd > EPS:
        parts.append("dd+")
    return "ACCEPT:" + ",".join(parts), d_ret, d_wr, d_dd


def go(mkt, profile, sid: str, name: str, spec: dict, days: int,
       base_m: dict | None = None) -> dict:
    from alphaforge_engine import backtest as bt
    t0 = time.monotonic()
    m = metrics(bt.run_backtest(
        mkt, spec, days=days, max_codes=600,
        capital=1_000_000.0, profile=profile,
    ))
    tag = ""
    if base_m is not None:
        verdict, dr, dw, dd = pareto(base_m, m)
        tag = f"  {verdict}  dret={dr:+.4f} dwr={dw:+.2f} ddd={dd:+.4f}"
    elapsed = time.monotonic() - t0
    print(
        f"{sid:8} {name:20} d{days} "
        f"ret={m['ret']!s:>8} wr={m['wr']!s:>6} dd={m['dd']!s:>8} "
        f"cal={m['cal']!s:>7} pf={m['pf']!s:>5} n={m['n']!s:>4} "
        f"{elapsed:4.1f}s{tag}",
        flush=True,
    )
    return m


def main() -> int:
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_api.deps import store

    reset_market()
    mkt = get_market()
    profile = store().profile()
    accepted: list[dict] = []

    daban = STRATEGY_MAP["daban"]
    base_d = go(mkt, profile, "daban", "baseline", copy.deepcopy(daban), 750)
    daban_vars = [
        ("ts6", {"time_stop": 6}),
        ("ts8", {"time_stop": 8}),
        ("amt08", {"filters": [
            {"field": "limit_up", "op": "is", "value": True},
            {"field": "amount", "op": ">=", "value": 0.8},
            {"field": "ind_limit_cnt", "op": ">=", "value": 2},
        ]}),
        ("vr11", {"filters": daban["filters"] + [
            {"field": "volratio", "op": ">=", "value": 1.1},
        ]}),
        ("vr12", {"filters": daban["filters"] + [
            {"field": "volratio", "op": ">=", "value": 1.2},
        ]}),
        ("gap05_7", {"gap_band": [0.5, 7]}),
        ("gap1_8", {"gap_band": [1, 8]}),
        ("w_ind", {"weights": {
            "ind_limit_cnt": 0.40, "volratio": 0.22,
            "ind_strength": 0.22, "ind_rank_pct": 0.16,
        }}),
        ("w_str", {"weights": {
            "ind_limit_cnt": 0.28, "volratio": 0.22,
            "ind_strength": 0.30, "ind_rank_pct": 0.20,
        }}),
        ("stop18", {"stop_atr": 1.8, "tp1_atr": 2.2, "tp2_atr": 3.5}),
        ("stop22", {"stop_atr": 2.2, "tp1_atr": 2.8, "tp2_atr": 4.2}),
        ("tp_asym", {"stop_atr": 1.5, "tp1_atr": 2.0, "tp2_atr": 4.5}),
        ("pb5", {"filters": daban["filters"] + [
            {"field": "pullback5", "op": "<=", "value": 5},
        ]}),
        ("rank50", {"filters": daban["filters"] + [
            {"field": "ind_rank_pct", "op": "<=", "value": 0.5},
        ]}),
        ("top2_ts8", {"top_n": 2, "time_stop": 8}),
    ]
    daban_ok: list[tuple] = []
    for name, patch in daban_vars:
        spec = copy.deepcopy(daban)
        spec.update(patch)
        m = go(mkt, profile, "daban", name, spec, 750, base_d)
        if pareto(base_d, m)[0].startswith("ACCEPT"):
            daban_ok.append((name, patch, m))

    second = STRATEGY_MAP["second"]
    base_s = go(mkt, profile, "second", "baseline", copy.deepcopy(second), 750)
    second_vars = [
        ("ts6", {"time_stop": 6}),
        ("ts8", {"time_stop": 8}),
        ("amt08", {"filters": [
            {"field": "limit_up", "op": "is", "value": True},
            {"field": "amount", "op": ">=", "value": 0.8},
            {"field": "ind_limit_cnt", "op": ">=", "value": 2},
        ]}),
        ("vr11", {"filters": second["filters"] + [
            {"field": "volratio", "op": ">=", "value": 1.1},
        ]}),
        ("vr12", {"filters": second["filters"] + [
            {"field": "volratio", "op": ">=", "value": 1.2},
        ]}),
        ("gap05_7", {"gap_band": [0.5, 7]}),
        ("w_ind", {"weights": {
            "ind_limit_cnt": 0.40, "volratio": 0.22,
            "ind_strength": 0.22, "ind_rank_pct": 0.16,
        }}),
        ("w_str", {"weights": {
            "ind_limit_cnt": 0.28, "volratio": 0.22,
            "ind_strength": 0.30, "ind_rank_pct": 0.20,
        }}),
        ("stop18", {"stop_atr": 1.8, "tp1_atr": 2.2, "tp2_atr": 3.5}),
        ("stop22", {"stop_atr": 2.2, "tp1_atr": 2.8, "tp2_atr": 4.2}),
        ("rank50", {"filters": second["filters"] + [
            {"field": "ind_rank_pct", "op": "<=", "value": 0.5},
        ]}),
    ]
    second_ok: list[tuple] = []
    for name, patch in second_vars:
        spec = copy.deepcopy(second)
        spec.update(patch)
        m = go(mkt, profile, "second", name, spec, 750, base_s)
        if pareto(base_s, m)[0].startswith("ACCEPT"):
            second_ok.append((name, patch, m))

    trend = STRATEGY_MAP["trend"]
    base_t = go(mkt, profile, "trend", "baseline", copy.deepcopy(trend), 750)
    trend_vars = [
        ("ts7", {"time_stop": 7}),
        ("top2", {"top_n": 2}),
        ("vr15", {"filters": [
            {"field": "mom5", "op": "<=", "value": 12},
            {"field": "mom60", "op": "<=", "value": 45},
            {"field": "volratio", "op": ">=", "value": 1.5},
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
        ("pb5", {"filters": trend["filters"] + [
            {"field": "pullback5", "op": "<=", "value": 5},
        ]}),
        ("pb4", {"filters": trend["filters"] + [
            {"field": "pullback5", "op": "<=", "value": 4},
        ]}),
        ("w_vol", {"weights": {
            "mom20": 0.30, "mom60": 0.22, "dist_high": 0.20,
            "volratio": 0.20, "vol20": 0.08,
        }}),
        ("w_mom", {"weights": {
            "mom20": 0.40, "mom60": 0.28, "dist_high": 0.18,
            "volratio": 0.10, "vol20": 0.04,
        }}),
        ("stop18", {"stop_atr": 1.8, "tp1_atr": 2.5, "tp2_atr": 4.0}),
        ("stop25", {"stop_atr": 2.5, "tp1_atr": 3.0, "tp2_atr": 4.5}),
        ("top2_ts7", {"top_n": 2, "time_stop": 7}),
        ("dist", {"filters": trend["filters"] + [
            {"field": "dist_high", "op": ">=", "value": -15},
        ]}),
    ]
    trend_ok: list[tuple] = []
    for name, patch in trend_vars:
        spec = copy.deepcopy(trend)
        spec.update(patch)
        m = go(mkt, profile, "trend", name, spec, 750, base_t)
        if pareto(base_t, m)[0].startswith("ACCEPT"):
            trend_ok.append((name, patch, m))

    dayvol = STRATEGY_MAP["dayvol"]
    base_v = go(mkt, profile, "dayvol", "baseline", copy.deepcopy(dayvol), 750)
    red = list(dayvol["filters"])
    dayvol_vars = [
        ("mpi1", {"max_per_industry": 1}),
        ("top1", {"top_n": 1}),
        ("amp_hi9", {"filters": [
            {**f, "value": 9} if f["field"] == "amp5" and f["op"] == "<=" else f
            for f in red
        ]}),
        ("chg_m4", {"filters": [
            {**f, "value": -4} if f["field"] == "change_pct" and f["op"] == ">=" else f
            for f in red
        ]}),
        ("vr14", {"filters": [
            {**f, "value": 1.4} if f["field"] == "volratio" else f for f in red
        ]}),
        ("amt1", {"filters": [
            {**f, "value": 1.0} if f["field"] == "amount" else f for f in red
        ]}),
        ("gap_off", {"gap_gate": False}),
        ("w_flow", {"weights": {
            "mainflow": 0.45, "volratio": 0.25, "amp5": 0.18, "mom20": 0.12,
        }}),
        ("w_vol", {"weights": {
            "mainflow": 0.30, "volratio": 0.35, "amp5": 0.20, "mom20": 0.15,
        }}),
        ("stop12", {"stop_atr": 1.2, "tp1_atr": 2.0, "tp2_atr": 3.5}),
        ("stop18", {"stop_atr": 1.8, "tp1_atr": 2.5, "tp2_atr": 4.0}),
        ("tp_hi", {"stop_atr": 1.5, "tp1_atr": 2.5, "tp2_atr": 4.5}),
        ("ma0", {"market_ma": 0}),
        ("mpi1_vr14", {
            "max_per_industry": 1,
            "filters": [
                {**f, "value": 1.4} if f["field"] == "volratio" else f for f in red
            ],
        }),
        ("chg_m4_top1", {
            "top_n": 1,
            "filters": [
                {**f, "value": -4} if f["field"] == "change_pct" and f["op"] == ">=" else f
                for f in red
            ],
        }),
    ]
    dayvol_ok: list[tuple] = []
    for name, patch in dayvol_vars:
        spec = copy.deepcopy(dayvol)
        spec.update(patch)
        m = go(mkt, profile, "dayvol", name, spec, 750, base_v)
        if pareto(base_v, m)[0].startswith("ACCEPT"):
            dayvol_ok.append((name, patch, m))

    print("\n=== 750 ACCEPT -> dual-window 250 ===", flush=True)
    bases750 = {
        "daban": (daban, base_d, daban_ok),
        "second": (second, base_s, second_ok),
        "trend": (trend, base_t, trend_ok),
        "dayvol": (dayvol, base_v, dayvol_ok),
    }
    for sid, (base_spec, _b750, oks) in bases750.items():
        if not oks:
            print(f"{sid}: none", flush=True)
            continue
        base250 = go(mkt, profile, sid, "baseline", copy.deepcopy(base_spec), 250)
        for name, patch, m750 in oks:
            spec = copy.deepcopy(base_spec)
            spec.update(patch)
            m250 = go(mkt, profile, sid, name, spec, 250, base250)
            tag250 = pareto(base250, m250)[0]
            if tag250.startswith("ACCEPT"):
                accepted.append({
                    "sid": sid, "name": name, "patch": patch,
                    "m750": m750, "m250": m250,
                })
                print(f"  DUAL-OK {sid}/{name}", flush=True)
            else:
                print(f"  250-fail {sid}/{name} -> {tag250}", flush=True)

    out = ROOT / "data" / "ab_tune5_accept.json"
    out.write_text(
        json.dumps(accepted, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    print(f"\n=== wrote {len(accepted)} dual-ok -> {out} ===", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
