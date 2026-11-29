"""Round5: stabilize gap winners for 250d; new axes under Pareto + dual window."""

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
    }


def pareto(base: dict, cand: dict):
    dr = cand["ret"] - base["ret"]
    dw = cand["wr"] - base["wr"]
    dd = cand["dd"] - base["dd"]
    worse = dr < -EPS or dw < -EPS or dd < -EPS
    better = dr > EPS or dw > EPS or dd > EPS
    if worse or not better:
        return "reject", dr, dw, dd
    parts = []
    if dr > EPS:
        parts.append("ret+")
    if dw > EPS:
        parts.append("wr+")
    if dd > EPS:
        parts.append("dd+")
    return "ACCEPT:" + ",".join(parts), dr, dw, dd


def go(mkt, profile, sid, name, spec, days, base_m=None):
    from alphaforge_engine import backtest as bt
    t0 = time.monotonic()
    m = metrics(bt.run_backtest(
        mkt, spec, days=days, max_codes=600, capital=1_000_000.0, profile=profile,
    ))
    tag = ""
    if base_m is not None:
        v, dr, dw, dd = pareto(base_m, m)
        tag = f"  {v}  dret={dr:+.4f} dwr={dw:+.2f} ddd={dd:+.4f}"
    elapsed = time.monotonic() - t0
    print(
        f"{sid:8} {name:22} d{days} "
        f"ret={m['ret']!s:>8} wr={m['wr']!s:>6} dd={m['dd']!s:>8} "
        f"cal={m['cal']!s:>7} n={m['n']!s:>4} {elapsed:4.1f}s{tag}",
        flush=True,
    )
    return m


def confirm(mkt, profile, sid, base_spec, cands, accepted):
    if not cands:
        print(f"{sid}: none@750", flush=True)
        return
    base250 = go(mkt, profile, sid, "baseline", copy.deepcopy(base_spec), 250)
    for name, patch, m750 in cands:
        spec = copy.deepcopy(base_spec)
        spec.update(patch)
        m250 = go(mkt, profile, sid, name, spec, 250, base250)
        if pareto(base250, m250)[0].startswith("ACCEPT"):
            accepted.append({
                "sid": sid, "name": name, "patch": patch,
                "m750": m750, "m250": m250,
            })
            print(f"  DUAL-OK {sid}/{name}", flush=True)
        else:
            print(f"  250-fail {sid}/{name}", flush=True)


def board_filters(base_filters, extra):
    return list(base_filters) + list(extra)


def main() -> int:
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_api.deps import store

    reset_market()
    mkt = get_market()
    profile = store().profile()
    accepted: list[dict] = []

    # ---- daban / second: gap 下沿在 750 有效，加过滤稳住 250 ----
    for sid in ("daban", "second"):
        base_spec = STRATEGY_MAP[sid]
        bf = base_spec["filters"]
        base750 = go(mkt, profile, sid, "baseline", copy.deepcopy(base_spec), 750)
        variants = [
            # gap08 + quality
            ("g08_vr11", {
                "gap_band": [0.8, 7],
                "filters": board_filters(bf, [
                    {"field": "volratio", "op": ">=", "value": 1.1},
                ]),
            }),
            ("g08_istr1", {
                "gap_band": [0.8, 7],
                "filters": board_filters(bf, [
                    {"field": "ind_strength", "op": ">=", "value": 1.0},
                ]),
            }),
            ("g08_amt1", {
                "gap_band": [0.8, 7],
                "filters": [
                    {"field": "limit_up", "op": "is", "value": True},
                    {"field": "amount", "op": ">=", "value": 1.0},
                    {"field": "ind_limit_cnt", "op": ">=", "value": 2},
                ],
            }),
            ("g08_mpi1", {"gap_band": [0.8, 7], "max_per_industry": 1}),
            ("g08_stop26", {
                "gap_band": [0.8, 7],
                "stop_atr": 2.6, "tp1_atr": 3.0, "tp2_atr": 5.0,
            }),
            ("g08_stop20", {
                "gap_band": [0.8, 7],
                "stop_atr": 2.0, "tp1_atr": 2.4, "tp2_atr": 4.5,
            }),
            ("g07_vr11", {
                "gap_band": [0.7, 7],
                "filters": board_filters(bf, [
                    {"field": "volratio", "op": ">=", "value": 1.1},
                ]),
            }),
            ("g07_istr1", {
                "gap_band": [0.7, 7],
                "filters": board_filters(bf, [
                    {"field": "ind_strength", "op": ">=", "value": 1.0},
                ]),
            }),
            ("g06_vr11", {
                "gap_band": [0.6, 7],
                "filters": board_filters(bf, [
                    {"field": "volratio", "op": ">=", "value": 1.1},
                ]),
            }),
            ("g06_amt1_vr11", {
                "gap_band": [0.6, 7],
                "filters": [
                    {"field": "limit_up", "op": "is", "value": True},
                    {"field": "amount", "op": ">=", "value": 1.0},
                    {"field": "ind_limit_cnt", "op": ">=", "value": 2},
                    {"field": "volratio", "op": ">=", "value": 1.1},
                ],
            }),
            # ATR / exit without gap change
            ("atr_def_up", {"stop_atr": 2.4, "tp1_atr": 2.8, "tp2_atr": 5.2}),
            ("atr_run", {"stop_atr": 2.2, "tp1_atr": 2.6, "tp2_atr": 5.5}),
            ("atr_fast", {"stop_atr": 2.0, "tp1_atr": 2.2, "tp2_atr": 4.0}),
            ("ts9", {"time_stop": 9}),
            ("ts8", {"time_stop": 8}),
            # weight micro
            ("w_vlift", {"weights": {
                "ind_limit_cnt": 0.36, "volratio": 0.28,
                "ind_strength": 0.20, "ind_rank_pct": 0.16,
            }}),
            ("w_ilift", {"weights": {
                "ind_limit_cnt": 0.38, "volratio": 0.24,
                "ind_strength": 0.22, "ind_rank_pct": 0.16,
            }}),
            ("w_mix", {"weights": {
                "ind_limit_cnt": 0.32, "volratio": 0.28,
                "ind_strength": 0.24, "ind_rank_pct": 0.16,
            }}),
            # participation / structure
            ("top4", {"top_n": 4}),
            ("top4_mpi2", {"top_n": 4, "max_per_industry": 2}),
            ("be_off", {"breakeven_after_tp1": 0}),
        ]
        cands = []
        for name, patch in variants:
            spec = copy.deepcopy(base_spec)
            spec.update(patch)
            m = go(mkt, profile, sid, name, spec, 750, base750)
            if pareto(base750, m)[0].startswith("ACCEPT"):
                cands.append((name, patch, m))
        confirm(mkt, profile, sid, base_spec, cands, accepted)

    # ---- trend: only microscopic moves that might not hurt dd ----
    trend = STRATEGY_MAP["trend"]
    base750 = go(mkt, profile, "trend", "baseline", copy.deepcopy(trend), 750)
    trend_vars = [
        ("w_tiny1", {"weights": {
            "mom20": 0.35, "mom60": 0.25, "dist_high": 0.22,
            "volratio": 0.12, "vol20": 0.06,
        }}),
        ("w_tiny2", {"weights": {
            "mom20": 0.34, "mom60": 0.26, "dist_high": 0.21,
            "volratio": 0.13, "vol20": 0.06,
        }}),
        ("vr132", {"filters": [
            {"field": "mom5", "op": "<=", "value": 12},
            {"field": "mom60", "op": "<=", "value": 45},
            {"field": "volratio", "op": ">=", "value": 1.32},
            {"field": "mom20", "op": ">=", "value": 8},
            {"field": "above_ma20", "op": "is", "value": True},
        ]}),
        ("mom5_119", {"filters": [
            {"field": "mom5", "op": "<=", "value": 11.9},
            {"field": "mom60", "op": "<=", "value": 45},
            {"field": "volratio", "op": ">=", "value": 1.3},
            {"field": "mom20", "op": ">=", "value": 8},
            {"field": "above_ma20", "op": "is", "value": True},
        ]}),
        ("atr_def", {"stop_atr": 2.2, "tp1_atr": 2.6, "tp2_atr": 5.0}),
        ("top3_keep", {}),
    ]
    cands = []
    for name, patch in trend_vars:
        if not patch:
            continue
        spec = copy.deepcopy(trend)
        spec.update(patch)
        m = go(mkt, profile, "trend", name, spec, 750, base750)
        if pareto(base750, m)[0].startswith("ACCEPT"):
            cands.append((name, patch, m))
    confirm(mkt, profile, "trend", trend, cands, accepted)

    # ---- dayvol: push return with weight/exit micro, keep wr/dd ----
    dayvol = STRATEGY_MAP["dayvol"]
    base750 = go(mkt, profile, "dayvol", "baseline", copy.deepcopy(dayvol), 750)
    red = list(dayvol["filters"])
    dayvol_vars = [
        ("w_v36", {"weights": {
            "mainflow": 0.29, "volratio": 0.36, "amp5": 0.20, "mom20": 0.15,
        }}),
        ("w_v37", {"weights": {
            "mainflow": 0.28, "volratio": 0.37, "amp5": 0.20, "mom20": 0.15,
        }}),
        ("w_v40_m25", {"weights": {
            "mainflow": 0.25, "volratio": 0.40, "amp5": 0.20, "mom20": 0.15,
        }}),
        ("w_amp22", {"weights": {
            "mainflow": 0.28, "volratio": 0.35, "amp5": 0.22, "mom20": 0.15,
        }}),
        ("w_mom18", {"weights": {
            "mainflow": 0.28, "volratio": 0.35, "amp5": 0.19, "mom20": 0.18,
        }}),
        ("amp_lo28", {"filters": [
            {**f, "value": 2.8} if f["field"] == "amp5" and f["op"] == ">=" else f
            for f in red
        ]}),
        ("amp_lo25", {"filters": [
            {**f, "value": 2.5} if f["field"] == "amp5" and f["op"] == ">=" else f
            for f in red
        ]}),
        ("vr115", {"filters": [
            {**f, "value": 1.15} if f["field"] == "volratio" else f for f in red
        ]}),
        ("chg_m55", {"filters": [
            {**f, "value": -5.5} if f["field"] == "change_pct" and f["op"] == ">=" else f
            for f in red
        ]}),
        ("stop14", {"stop_atr": 1.4, "tp1_atr": 2.0, "tp2_atr": 3.5}),
        ("stop16", {"stop_atr": 1.6, "tp1_atr": 2.2, "tp2_atr": 3.8}),
        ("tp22", {"stop_atr": 1.5, "tp1_atr": 2.2, "tp2_atr": 3.5}),
        ("top2_mpi1", {"max_per_industry": 1}),
        ("w_v36_amp28", {
            "weights": {
                "mainflow": 0.29, "volratio": 0.36, "amp5": 0.20, "mom20": 0.15,
            },
            "filters": [
                {**f, "value": 2.8} if f["field"] == "amp5" and f["op"] == ">=" else f
                for f in red
            ],
        }),
    ]
    cands = []
    for name, patch in dayvol_vars:
        spec = copy.deepcopy(dayvol)
        spec.update(patch)
        m = go(mkt, profile, "dayvol", name, spec, 750, base750)
        if pareto(base750, m)[0].startswith("ACCEPT"):
            cands.append((name, patch, m))
    confirm(mkt, profile, "dayvol", dayvol, cands, accepted)

    # pick best dual-ok per sid by 750 ret, then by wr, then by dd
    best: dict[str, dict] = {}
    for a in accepted:
        cur = best.get(a["sid"])
        if cur is None:
            best[a["sid"]] = a
            continue
        m, c = a["m750"], cur["m750"]
        if (m["ret"], m["wr"], m["dd"]) > (c["ret"], c["wr"], c["dd"]):
            best[a["sid"]] = a

    out = ROOT / "data" / "ab_tune6_accept.json"
    payload = {"all": accepted, "best": best}
    out.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    print(f"\n=== dual-ok={len(accepted)} best={list(best)} -> {out} ===", flush=True)
    for sid, a in best.items():
        m = a["m750"]
        print(
            f"  BEST {sid}/{a['name']} ret={m['ret']} wr={m['wr']} dd={m['dd']}",
            flush=True,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
