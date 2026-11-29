"""Round7c: rescue stop25 return lift by cutting dd (boards); dayvol already has win."""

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
        f"{sid:8} {name:26} d{days} "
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

    for sid in ("daban", "second"):
        base = STRATEGY_MAP[sid]
        fs = list(base["filters"])
        variants = []
        for stop, tp1, tp2 in [
            (2.3, 2.8, 4.2), (2.4, 2.9, 4.4), (2.5, 3.0, 4.5),
            (2.5, 3.2, 5.0), (2.45, 3.0, 4.5), (2.35, 2.9, 4.3),
        ]:
            variants.append((
                f"s{stop}_t{tp1}_{tp2}",
                {"stop_atr": stop, "tp1_atr": tp1, "tp2_atr": tp2},
            ))
            variants.append((
                f"s{stop}_t{tp1}_{tp2}_top2",
                {"stop_atr": stop, "tp1_atr": tp1, "tp2_atr": tp2, "top_n": 2},
            ))
            variants.append((
                f"s{stop}_t{tp1}_{tp2}_vr11",
                {
                    "stop_atr": stop, "tp1_atr": tp1, "tp2_atr": tp2,
                    "filters": [
                        f if f["field"] != "volratio" else {**f, "value": 1.1}
                        for f in fs
                    ],
                },
            ))
            variants.append((
                f"s{stop}_t{tp1}_{tp2}_mpi1",
                {
                    "stop_atr": stop, "tp1_atr": tp1, "tp2_atr": tp2,
                    "max_per_industry": 1,
                },
            ))
        # sent6 failed 750 on ret; try sent6 + wider hold / stop to recover ret
        variants += [
            ("sent6_ts8", {"sent_min_top": 6, "time_stop": 8}),
            ("sent6_ts9", {"sent_min_top": 6, "time_stop": 9}),
            ("sent6_stop25", {
                "sent_min_top": 6, "stop_atr": 2.5, "tp1_atr": 3.0, "tp2_atr": 4.5,
            }),
            ("sent6_stop22_tp30", {
                "sent_min_top": 6, "stop_atr": 2.2, "tp1_atr": 3.0, "tp2_atr": 5.0,
            }),
            ("sent6_gap07_hi8", {"sent_min_top": 6, "gap_band": [0.7, 8]}),
        ]
        hunt(mkt, profile, sid, base, variants, accepted)

    # dayvol: apply best ATR + try one more stack
    dayvol = STRATEGY_MAP["dayvol"]
    atr = {"stop_atr": 1.3, "tp1_atr": 2.2, "tp2_atr": 4.0}
    hunt(mkt, profile, "dayvol", dayvol, [
        ("atr_best", atr),
        ("atr_best_tp42", {"stop_atr": 1.3, "tp1_atr": 2.2, "tp2_atr": 4.2}),
        ("atr_best_tp45", {"stop_atr": 1.3, "tp1_atr": 2.2, "tp2_atr": 4.5}),
        ("atr_best_stop12", {"stop_atr": 1.2, "tp1_atr": 2.2, "tp2_atr": 4.0}),
        ("atr_best_tp24", {"stop_atr": 1.3, "tp1_atr": 2.4, "tp2_atr": 4.0}),
        ("atr_12_22_42", {"stop_atr": 1.2, "tp1_atr": 2.2, "tp2_atr": 4.2}),
        ("atr_14_22_40", {"stop_atr": 1.4, "tp1_atr": 2.2, "tp2_atr": 4.0}),
        ("atr_13_20_40", {"stop_atr": 1.3, "tp1_atr": 2.0, "tp2_atr": 4.0}),
    ], accepted)

    best = {}
    for a in accepted:
        cur = best.get(a["sid"])
        if cur is None or a["m750"]["ret"] > cur["m750"]["ret"]:
            best[a["sid"]] = a
    out = ROOT / "data" / "ab_tune7c_accept.json"
    out.write_text(
        json.dumps({"all": accepted, "best": best}, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    print(f"\n=== dual-ok {len(accepted)} best={list(best)} -> {out} ===", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
