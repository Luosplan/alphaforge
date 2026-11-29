"""Round7: Pareto from CURRENT baselines; 250-first then 750 confirm."""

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


def pareto(base: dict, cand: dict) -> tuple[str, float, float, float]:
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
        mkt, spec, days=days, max_codes=600,
        capital=1_000_000.0, profile=profile,
    ))
    tag = ""
    if base_m is not None:
        v, dr, dw, dd = pareto(base_m, m)
        tag = f"  {v}  dret={dr:+.4f} dwr={dw:+.2f} ddd={dd:+.4f}"
    elapsed = time.monotonic() - t0
    print(
        f"{sid:8} {name:22} d{days} "
        f"ret={m['ret']!s:>8} wr={m['wr']!s:>6} dd={m['dd']!s:>8} "
        f"ann={m['ann']!s:>7} n={m['n']!s:>4} {elapsed:4.1f}s{tag}",
        flush=True,
    )
    return m


def hunt(mkt, profile, sid, base_spec, variants, accepted):
    base250 = go(mkt, profile, sid, "baseline", copy.deepcopy(base_spec), 250)
    ok250 = []
    for name, patch in variants:
        spec = copy.deepcopy(base_spec)
        spec.update(patch)
        m250 = go(mkt, profile, sid, name, spec, 250, base250)
        if pareto(base250, m250)[0].startswith("ACCEPT"):
            ok250.append((name, patch, m250))
    if not ok250:
        print(f"{sid}: none@250", flush=True)
        return
    base750 = go(mkt, profile, sid, "baseline", copy.deepcopy(base_spec), 750)
    for name, patch, m250 in ok250:
        spec = copy.deepcopy(base_spec)
        spec.update(patch)
        m750 = go(mkt, profile, sid, name, spec, 750, base750)
        if pareto(base750, m750)[0].startswith("ACCEPT"):
            accepted.append({
                "sid": sid, "name": name, "patch": patch,
                "m250": m250, "m750": m750,
            })
            print(f"  DUAL-OK {sid}/{name}", flush=True)
        else:
            print(f"  750-fail {sid}/{name}", flush=True)


def main() -> int:
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_api.deps import store

    reset_market()
    mkt = get_market()
    profile = store().profile()
    accepted: list[dict] = []

    daban = STRATEGY_MAP["daban"]
    df = list(daban["filters"])
    hunt(mkt, profile, "daban", daban, [
        ("gap07_vr108", {
            "filters": [
                f if f["field"] != "volratio" else {**f, "value": 1.08}
                for f in df
            ],
        }),
        ("gap07_vr11", {
            "filters": [
                f if f["field"] != "volratio" else {**f, "value": 1.1}
                for f in df
            ],
        }),
        ("gap065_vr105", {"gap_band": [0.65, 7]}),
        ("gap075_vr105", {"gap_band": [0.75, 7]}),
        ("gap07_hi75", {"gap_band": [0.7, 7.5]}),
        ("gap07_hi8", {"gap_band": [0.7, 8]}),
        ("w_vol", {"weights": {
            "ind_limit_cnt": 0.30, "volratio": 0.32,
            "ind_strength": 0.22, "ind_rank_pct": 0.16,
        }}),
        ("w_ind2", {"weights": {
            "ind_limit_cnt": 0.38, "volratio": 0.24,
            "ind_strength": 0.22, "ind_rank_pct": 0.16,
        }}),
        ("stop20", {"stop_atr": 2.0, "tp1_atr": 2.5, "tp2_atr": 4.0}),
        ("stop24", {"stop_atr": 2.4, "tp1_atr": 3.0, "tp2_atr": 4.5}),
        ("tp_run", {"stop_atr": 2.2, "tp1_atr": 2.5, "tp2_atr": 5.0}),
        ("flow", {"filters": df + [
            {"field": "mainflow", "op": ">", "value": 0},
        ]}),
        ("gap07_vr108_wvol", {
            "filters": [
                f if f["field"] != "volratio" else {**f, "value": 1.08}
                for f in df
            ],
            "weights": {
                "ind_limit_cnt": 0.30, "volratio": 0.32,
                "ind_strength": 0.22, "ind_rank_pct": 0.16,
            },
        }),
        ("top2_vr11", {
            "top_n": 2,
            "filters": [
                f if f["field"] != "volratio" else {**f, "value": 1.1}
                for f in df
            ],
        }),
    ], accepted)

    second = STRATEGY_MAP["second"]
    sf = list(second["filters"])
    hunt(mkt, profile, "second", second, [
        ("gap07_vr108", {
            "filters": [
                f if f["field"] != "volratio" else {**f, "value": 1.08}
                for f in sf
            ],
        }),
        ("gap07_vr11", {
            "filters": [
                f if f["field"] != "volratio" else {**f, "value": 1.1}
                for f in sf
            ],
        }),
        ("gap065_vr105", {"gap_band": [0.65, 7]}),
        ("gap075_vr105", {"gap_band": [0.75, 7]}),
        ("gap07_hi75", {"gap_band": [0.7, 7.5]}),
        ("w_vol", {"weights": {
            "ind_limit_cnt": 0.30, "volratio": 0.32,
            "ind_strength": 0.22, "ind_rank_pct": 0.16,
        }}),
        ("w_ind2", {"weights": {
            "ind_limit_cnt": 0.38, "volratio": 0.24,
            "ind_strength": 0.22, "ind_rank_pct": 0.16,
        }}),
        ("stop20", {"stop_atr": 2.0, "tp1_atr": 2.5, "tp2_atr": 4.0}),
        ("stop24", {"stop_atr": 2.4, "tp1_atr": 3.0, "tp2_atr": 4.5}),
        ("flow", {"filters": sf + [
            {"field": "mainflow", "op": ">", "value": 0},
        ]}),
        ("gap08_vr105", {
            "gap_band": [0.8, 7],
            "filters": sf,
        }),
        ("gap07_vr108_wvol", {
            "filters": [
                f if f["field"] != "volratio" else {**f, "value": 1.08}
                for f in sf
            ],
            "weights": {
                "ind_limit_cnt": 0.30, "volratio": 0.32,
                "ind_strength": 0.22, "ind_rank_pct": 0.16,
            },
        }),
    ], accepted)

    trend = STRATEGY_MAP["trend"]
    hunt(mkt, profile, "trend", trend, [
        ("w_vol14", {"weights": {
            "mom20": 0.32, "mom60": 0.24, "dist_high": 0.22,
            "volratio": 0.14, "vol20": 0.08,
        }}),
        ("w_vol15", {"weights": {
            "mom20": 0.31, "mom60": 0.24, "dist_high": 0.22,
            "volratio": 0.15, "vol20": 0.08,
        }}),
        ("w_mom32", {"weights": {
            "mom20": 0.32, "mom60": 0.26, "dist_high": 0.22,
            "volratio": 0.13, "vol20": 0.07,
        }}),
        ("w_dh20", {"weights": {
            "mom20": 0.33, "mom60": 0.25, "dist_high": 0.20,
            "volratio": 0.14, "vol20": 0.08,
        }}),
        ("stop20", {"stop_atr": 2.0, "tp1_atr": 2.5, "tp2_atr": 4.0}),
        ("stop24", {"stop_atr": 2.4, "tp1_atr": 3.0, "tp2_atr": 4.5}),
        ("ts7", {"time_stop": 7}),
        ("vr135", {"filters": [
            {"field": "mom5", "op": "<=", "value": 12},
            {"field": "mom60", "op": "<=", "value": 45},
            {"field": "volratio", "op": ">=", "value": 1.35},
            {"field": "mom20", "op": ">=", "value": 8},
            {"field": "above_ma20", "op": "is", "value": True},
        ]}),
        ("mom5_115", {"filters": [
            {"field": "mom5", "op": "<=", "value": 11.5},
            {"field": "mom60", "op": "<=", "value": 45},
            {"field": "volratio", "op": ">=", "value": 1.3},
            {"field": "mom20", "op": ">=", "value": 8},
            {"field": "above_ma20", "op": "is", "value": True},
        ]}),
        ("w_vol14_stop22", {
            "weights": {
                "mom20": 0.32, "mom60": 0.24, "dist_high": 0.22,
                "volratio": 0.14, "vol20": 0.08,
            },
            "stop_atr": 2.2, "tp1_atr": 2.8, "tp2_atr": 4.2,
        }),
    ], accepted)

    dayvol = STRATEGY_MAP["dayvol"]
    red = list(dayvol["filters"])
    hunt(mkt, profile, "dayvol", dayvol, [
        ("w_vol38", {"weights": {
            "mainflow": 0.28, "volratio": 0.38, "amp5": 0.20, "mom20": 0.14,
        }}),
        ("w_vol36", {"weights": {
            "mainflow": 0.29, "volratio": 0.36, "amp5": 0.20, "mom20": 0.15,
        }}),
        ("amp_hi11", {"filters": [
            {**f, "value": 11} if f["field"] == "amp5" and f["op"] == "<=" else f
            for f in red
        ]}),
        ("amp_lo28", {"filters": [
            {**f, "value": 2.8} if f["field"] == "amp5" and f["op"] == ">=" else f
            for f in red
        ]}),
        ("vr125", {"filters": [
            {**f, "value": 1.25} if f["field"] == "volratio" else f for f in red
        ]}),
        ("chg_m55", {"filters": [
            {**f, "value": -5.5} if f["field"] == "change_pct" and f["op"] == ">=" else f
            for f in red
        ]}),
        ("pale_green", {"filters": [
            {**f, "value": 0.5} if f["field"] == "change_pct" and f["op"] == "<" else f
            for f in red
        ]}),
        ("stop16_tp28", {"stop_atr": 1.6, "tp1_atr": 2.8, "tp2_atr": 4.0}),
        ("stop14_tp25", {"stop_atr": 1.4, "tp1_atr": 2.5, "tp2_atr": 4.0}),
        ("ts2_tp45", {"stop_atr": 1.5, "tp1_atr": 2.2, "tp2_atr": 4.5}),
        ("ma40", {"market_ma": 40}),
        ("ma80", {"market_ma": 80}),
        ("flow_net", {
            "filters": [
                f for f in red if f["field"] != "mainflow"
            ] + [{"field": "main_net", "op": ">", "value": 0}],
            "weights": {
                "main_net": 0.30, "volratio": 0.35, "amp5": 0.20, "mom20": 0.15,
            },
        }),
        ("soft_amp_vr", {"filters": [
            {"field": "amp5", "op": ">=", "value": 2.8},
            {"field": "amp5", "op": "<=", "value": 10},
            {"field": "amount", "op": ">=", "value": 0.8},
            {"field": "change_pct", "op": "<", "value": 0},
            {"field": "change_pct", "op": ">=", "value": -6},
            {"field": "volratio", "op": ">=", "value": 1.25},
            {"field": "mainflow", "op": ">", "value": 0},
            {"field": "above_ma20", "op": "is", "value": True},
            {"field": "limit_up", "op": "is", "value": False},
        ]}),
        ("w_vol36_amp11", {
            "weights": {
                "mainflow": 0.29, "volratio": 0.36, "amp5": 0.20, "mom20": 0.15,
            },
            "filters": [
                {**f, "value": 11} if f["field"] == "amp5" and f["op"] == "<=" else f
                for f in red
            ],
        }),
    ], accepted)

    # pick best per sid by 750 return among dual-ok
    best: dict[str, dict] = {}
    for a in accepted:
        cur = best.get(a["sid"])
        if cur is None or a["m750"]["ret"] > cur["m750"]["ret"]:
            best[a["sid"]] = a

    out = ROOT / "data" / "ab_tune7_accept.json"
    out.write_text(
        json.dumps({"all": accepted, "best": best}, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    print(f"\n=== dual-ok {len(accepted)} best={list(best)} -> {out} ===", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
