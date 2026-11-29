"""Round7b: unlock return — ma0 stacks, exit grids, sent gate; 250-first Pareto."""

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
    if dr < -EPS or dw < -EPS or dd < -EPS:
        return "reject", dr, dw, dd
    if not (dr > EPS or dw > EPS or dd > EPS):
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
        f"{sid:8} {name:24} d{days} "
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


def main():
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_api.deps import store

    reset_market()
    mkt = get_market()
    profile = store().profile()
    accepted = []

    dayvol = STRATEGY_MAP["dayvol"]
    # start from current + pending tp45 as optional base exploration
    hunt(mkt, profile, "dayvol", dayvol, [
        ("tp45", {"stop_atr": 1.5, "tp1_atr": 2.2, "tp2_atr": 4.5}),
        ("ma0", {"market_ma": 0}),
        ("ma0_stop12", {"market_ma": 0, "stop_atr": 1.2, "tp1_atr": 2.0, "tp2_atr": 3.5}),
        ("ma0_stop12_tp28", {"market_ma": 0, "stop_atr": 1.2, "tp1_atr": 2.8, "tp2_atr": 4.0}),
        ("ma0_top1", {"market_ma": 0, "top_n": 1}),
        ("ma0_mpi1", {"market_ma": 0, "max_per_industry": 1}),
        ("ma0_top1_stop12", {
            "market_ma": 0, "top_n": 1,
            "stop_atr": 1.2, "tp1_atr": 2.5, "tp2_atr": 4.0,
        }),
        ("ma0_vr14", {
            "market_ma": 0,
            "filters": [
                {**f, "value": 1.4} if f["field"] == "volratio" else f
                for f in dayvol["filters"]
            ],
        }),
        ("ma0_amt12", {
            "market_ma": 0,
            "filters": [
                {**f, "value": 1.2} if f["field"] == "amount" else f
                for f in dayvol["filters"]
            ],
        }),
        ("ma0_chg_m4", {
            "market_ma": 0,
            "filters": [
                {**f, "value": -4} if f["field"] == "change_pct" and f["op"] == ">=" else f
                for f in dayvol["filters"]
            ],
        }),
        ("ma0_stop12_vr14", {
            "market_ma": 0, "stop_atr": 1.2, "tp1_atr": 2.5, "tp2_atr": 4.0,
            "filters": [
                {**f, "value": 1.4} if f["field"] == "volratio" else f
                for f in dayvol["filters"]
            ],
        }),
        ("ma0_stop12_top1_vr14", {
            "market_ma": 0, "top_n": 1,
            "stop_atr": 1.2, "tp1_atr": 2.5, "tp2_atr": 4.0,
            "filters": [
                {**f, "value": 1.4} if f["field"] == "volratio" else f
                for f in dayvol["filters"]
            ],
        }),
        ("ma20", {"market_ma": 20}),
        ("ma30", {"market_ma": 30}),
        ("stop15_tp22_tp45", {"stop_atr": 1.5, "tp1_atr": 2.2, "tp2_atr": 4.5}),
        ("stop13_tp22_tp40", {"stop_atr": 1.3, "tp1_atr": 2.2, "tp2_atr": 4.0}),
        ("stop15_tp24_tp50", {"stop_atr": 1.5, "tp1_atr": 2.4, "tp2_atr": 5.0}),
    ], accepted)

    daban = STRATEGY_MAP["daban"]
    hunt(mkt, profile, "daban", daban, [
        ("sent4", {"sent_min_top": 4}),
        ("sent6", {"sent_min_top": 6}),
        ("stop23", {"stop_atr": 2.3, "tp1_atr": 2.8, "tp2_atr": 4.2}),
        ("stop25", {"stop_atr": 2.5, "tp1_atr": 3.0, "tp2_atr": 4.5}),
        ("stop26", {"stop_atr": 2.6, "tp1_atr": 3.2, "tp2_atr": 4.8}),
        ("stop22_tp30_50", {"stop_atr": 2.2, "tp1_atr": 3.0, "tp2_atr": 5.0}),
        ("stop22_tp28_55", {"stop_atr": 2.2, "tp1_atr": 2.8, "tp2_atr": 5.5}),
        ("ts8", {"time_stop": 8}),
        ("ts6", {"time_stop": 6}),
        ("top4", {"top_n": 4}),
        ("sent4_stop25", {"sent_min_top": 4, "stop_atr": 2.5, "tp1_atr": 3.0, "tp2_atr": 4.5}),
        ("gap07_vr105_stop25", {
            "stop_atr": 2.5, "tp1_atr": 3.0, "tp2_atr": 4.5,
        }),
        ("w_mix", {"weights": {
            "ind_limit_cnt": 0.36, "volratio": 0.28,
            "ind_strength": 0.20, "ind_rank_pct": 0.16,
        }}),
    ], accepted)

    second = STRATEGY_MAP["second"]
    hunt(mkt, profile, "second", second, [
        ("sent4", {"sent_min_top": 4}),
        ("sent6", {"sent_min_top": 6}),
        ("stop23", {"stop_atr": 2.3, "tp1_atr": 2.8, "tp2_atr": 4.2}),
        ("stop25", {"stop_atr": 2.5, "tp1_atr": 3.0, "tp2_atr": 4.5}),
        ("stop26", {"stop_atr": 2.6, "tp1_atr": 3.2, "tp2_atr": 4.8}),
        ("stop22_tp30_50", {"stop_atr": 2.2, "tp1_atr": 3.0, "tp2_atr": 5.0}),
        ("ts8", {"time_stop": 8}),
        ("ts6", {"time_stop": 6}),
        ("top4", {"top_n": 4}),
        ("sent4_stop25", {"sent_min_top": 4, "stop_atr": 2.5, "tp1_atr": 3.0, "tp2_atr": 4.5}),
        ("w_mix", {"weights": {
            "ind_limit_cnt": 0.36, "volratio": 0.28,
            "ind_strength": 0.20, "ind_rank_pct": 0.16,
        }}),
    ], accepted)

    trend = STRATEGY_MAP["trend"]
    hunt(mkt, profile, "trend", trend, [
        ("w_vol145", {"weights": {
            "mom20": 0.315, "mom60": 0.245, "dist_high": 0.22,
            "volratio": 0.145, "vol20": 0.075,
        }}),
        ("w_vol155", {"weights": {
            "mom20": 0.31, "mom60": 0.24, "dist_high": 0.215,
            "volratio": 0.155, "vol20": 0.08,
        }}),
        ("w_vol16", {"weights": {
            "mom20": 0.30, "mom60": 0.24, "dist_high": 0.22,
            "volratio": 0.16, "vol20": 0.08,
        }}),
        ("stop21", {"stop_atr": 2.1, "tp1_atr": 2.6, "tp2_atr": 4.0}),
        ("stop23", {"stop_atr": 2.3, "tp1_atr": 2.9, "tp2_atr": 4.3}),
        ("tp_run", {"stop_atr": 2.2, "tp1_atr": 2.8, "tp2_atr": 5.0}),
        ("top4", {"top_n": 4}),
        ("mpi2", {"max_per_industry": 2}),
    ], accepted)

    best = {}
    for a in accepted:
        cur = best.get(a["sid"])
        if cur is None or a["m750"]["ret"] > cur["m750"]["ret"]:
            best[a["sid"]] = a
    out = ROOT / "data" / "ab_tune7b_accept.json"
    out.write_text(
        json.dumps({"all": accepted, "best": best}, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    print(f"\n=== dual-ok {len(accepted)} best={list(best)} -> {out} ===", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
