"""Gap micro-grid + trend soft + dayvol weight stack; Pareto dual-window."""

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
        mkt, spec, days=days, max_codes=600, capital=1_000_000.0, profile=profile,
    ))
    tag = ""
    if base_m is not None:
        v, dr, dw, dd = pareto(base_m, m)
        tag = f"  {v}  dret={dr:+.4f} dwr={dw:+.2f} ddd={dd:+.4f}"
    elapsed = time.monotonic() - t0
    print(
        f"{sid:8} {name:18} d{days} "
        f"ret={m['ret']!s:>8} wr={m['wr']!s:>6} dd={m['dd']!s:>8} "
        f"n={m['n']!s:>4} {elapsed:4.1f}s{tag}",
        flush=True,
    )
    return m


def confirm(mkt, profile, sid, base_spec, cands, accepted):
    if not cands:
        print(f"{sid} none@750", flush=True)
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


def main() -> int:
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_api.deps import store

    reset_market()
    mkt = get_market()
    profile = store().profile()
    accepted: list[dict] = []

    for sid in ("daban", "second"):
        base_spec = STRATEGY_MAP[sid]
        base750 = go(mkt, profile, sid, "baseline", copy.deepcopy(base_spec), 750)
        cands = []
        for name, patch in [
            ("gap06_7", {"gap_band": [0.6, 7]}),
            ("gap07_7", {"gap_band": [0.7, 7]}),
            ("gap08_7", {"gap_band": [0.8, 7]}),
            ("gap09_7", {"gap_band": [0.9, 7]}),
            ("gap05_65", {"gap_band": [0.5, 6.5]}),
            ("gap08_65", {"gap_band": [0.8, 6.5]}),
            ("ts8_gap08", {"time_stop": 8, "gap_band": [0.8, 7]}),
            ("w_ind_gap08", {
                "gap_band": [0.8, 7],
                "weights": {
                    "ind_limit_cnt": 0.40, "volratio": 0.22,
                    "ind_strength": 0.22, "ind_rank_pct": 0.16,
                },
            }),
        ]:
            spec = copy.deepcopy(base_spec)
            spec.update(patch)
            m = go(mkt, profile, sid, name, spec, 750, base750)
            if pareto(base750, m)[0].startswith("ACCEPT"):
                cands.append((name, patch, m))
        confirm(mkt, profile, sid, base_spec, cands, accepted)

    trend = STRATEGY_MAP["trend"]
    base750 = go(mkt, profile, "trend", "baseline", copy.deepcopy(trend), 750)
    cands = []
    for name, patch in [
        ("top2_stop22", {
            "top_n": 2, "stop_atr": 2.2, "tp1_atr": 2.8, "tp2_atr": 4.0,
        }),
        ("vr14", {"filters": [
            {"field": "mom5", "op": "<=", "value": 12},
            {"field": "mom60", "op": "<=", "value": 45},
            {"field": "volratio", "op": ">=", "value": 1.4},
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
        ("w_bal", {"weights": {
            "mom20": 0.32, "mom60": 0.24, "dist_high": 0.22,
            "volratio": 0.14, "vol20": 0.08,
        }}),
        ("stop20", {"stop_atr": 2.0, "tp1_atr": 2.5, "tp2_atr": 4.0}),
    ]:
        spec = copy.deepcopy(trend)
        spec.update(patch)
        m = go(mkt, profile, "trend", name, spec, 750, base750)
        if pareto(base750, m)[0].startswith("ACCEPT"):
            cands.append((name, patch, m))
    confirm(mkt, profile, "trend", trend, cands, accepted)

    dayvol = STRATEGY_MAP["dayvol"]
    base750 = go(mkt, profile, "dayvol", "baseline", copy.deepcopy(dayvol), 750)
    cands = []
    for name, patch in [
        ("w_vol", {"weights": {
            "mainflow": 0.30, "volratio": 0.35, "amp5": 0.20, "mom20": 0.15,
        }}),
        ("w_vol_gapoff", {
            "weights": {
                "mainflow": 0.30, "volratio": 0.35, "amp5": 0.20, "mom20": 0.15,
            },
            "gap_gate": False,
        }),
        ("w_vol2", {"weights": {
            "mainflow": 0.28, "volratio": 0.38, "amp5": 0.20, "mom20": 0.14,
        }}),
        ("w_vol3", {"weights": {
            "mainflow": 0.25, "volratio": 0.40, "amp5": 0.20, "mom20": 0.15,
        }}),
    ]:
        spec = copy.deepcopy(dayvol)
        spec.update(patch)
        m = go(mkt, profile, "dayvol", name, spec, 750, base750)
        if pareto(base750, m)[0].startswith("ACCEPT"):
            cands.append((name, patch, m))
    confirm(mkt, profile, "dayvol", dayvol, cands, accepted)

    out = ROOT / "data" / "ab_tune5b_accept.json"
    out.write_text(
        json.dumps(accepted, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    print(f"wrote {len(accepted)} -> {out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
