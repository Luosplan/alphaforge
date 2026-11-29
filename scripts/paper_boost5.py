"""Paper boost5: combo patches from boost4 frontier — lift pnl/wr, hold dd."""

from __future__ import annotations

import copy
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in ("packages/core", "packages/data", "packages/engine", "packages/api"):
    sys.path.insert(0, str(ROOT / p))


def paper_run(mkt, profile, sid: str, spec: dict, start_last: str) -> dict:
    from alphaforge_engine import paper, harness
    from alphaforge_core.metrics import max_drawdown as _mdd

    paper.MAX_CATCHUP = 90
    acc = paper.empty_account(sid, spec.get("name") or sid, spec)
    acc["last_run"] = start_last
    acc, _ = paper.step(mkt, acc, profile)
    snap = paper.snapshot(mkt, acc)
    sum_ = snap.get("summary") or {}
    stats = snap.get("statistics") or {}
    eq = [float(r["value"]) for r in (acc.get("equity") or []) if r.get("value") is not None]
    dd = float(_mdd(eq)[0]) if len(eq) >= 2 else 0.0
    gv = harness.graduate_verdict(snap)
    return {
        "pnl_pct": float(sum_.get("pnl_pct") or 0),
        "closed": int(stats.get("closed_count") or 0),
        "win_rate": float(stats.get("win_rate") or 0),
        "dd": dd,
        "grad": gv.get("action"),
    }


def score(p: dict) -> tuple:
    # graduate-friendly: dd<=25 hard preference, then pnl, wr, -dd
    under = 1 if p["dd"] <= 0.25 + 1e-9 else 0
    return (under, p["pnl_pct"], p["win_rate"], -p["dd"], p["closed"])


def dominates(a: dict, b: dict) -> bool:
    """a weakly better on pnl, wr, -dd with at least one strict."""
    return (
        a["pnl_pct"] + 1e-9 >= b["pnl_pct"]
        and a["win_rate"] + 1e-9 >= b["win_rate"]
        and a["dd"] <= b["dd"] + 1e-9
        and (
            a["pnl_pct"] > b["pnl_pct"] + 0.2
            or a["win_rate"] > b["win_rate"] + 0.2
            or a["dd"] < b["dd"] - 0.005
        )
    )


def _tr(**kw):
    return [
        {"field": "mom5", "op": "<=", "value": kw.get("mom5", 9)},
        {"field": "mom60", "op": "<=", "value": kw.get("mom60", 45)},
        {"field": "volratio", "op": ">=", "value": kw.get("vr", 1.3)},
        {"field": "mom20", "op": ">=", "value": kw.get("mom20", 12)},
        {"field": "above_ma20", "op": "is", "value": True},
    ]


def _dv(**kw):
    return [
        {"field": "amp5", "op": ">=", "value": kw.get("amp_lo", 3.0)},
        {"field": "amp5", "op": "<=", "value": kw.get("amp_hi", 10)},
        {"field": "amount", "op": ">=", "value": kw.get("amt", 0.8)},
        {"field": "change_pct", "op": "<", "value": 0},
        {"field": "change_pct", "op": ">=", "value": kw.get("chg", -6)},
        {"field": "volratio", "op": ">=", "value": kw.get("vr", 1.2)},
        {"field": "mainflow", "op": ">", "value": kw.get("mf", 0.5)},
        {"field": "above_ma20", "op": "is", "value": True},
        {"field": "limit_up", "op": "is", "value": False},
    ]


def main() -> int:
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_api.deps import store

    t0 = time.monotonic()
    reset_market()
    mkt = get_market()
    profile = store().profile()
    dates = [d.isoformat() for d in mkt.dates]
    start_last = dates[max(0, len(dates) - 80)]

    cands = {
        "daban": [
            ("cur", {}),
            ("gap10_mw50", {"gap_band": [1.0, 5], "max_weight": 0.50}),
            ("gap10_mw50_s11", {"gap_band": [1.0, 5], "max_weight": 0.50, "stop_atr": 1.1}),
            ("gap10_mw48", {"gap_band": [1.0, 5], "max_weight": 0.48}),
            ("gap10_mw52", {"gap_band": [1.0, 5], "max_weight": 0.52}),
            ("gap11_mw50", {"gap_band": [1.1, 5], "max_weight": 0.50}),
            ("gap11_mw50_s11", {"gap_band": [1.1, 5], "max_weight": 0.50, "stop_atr": 1.1}),
            ("gap10_mw50_tp24", {
                "gap_band": [1.0, 5], "max_weight": 0.50,
                "tp1_atr": 2.4, "tp2_atr": 4.8,
            }),
            ("gap10_mw50_tp20", {
                "gap_band": [1.0, 5], "max_weight": 0.50,
                "tp1_atr": 2.0, "tp2_atr": 4.0,
            }),
            ("gap10_mw50_ts2", {"gap_band": [1.0, 5], "max_weight": 0.50, "time_stop": 2}),
            ("mw50_s11", {"max_weight": 0.50, "stop_atr": 1.1}),
            ("mw50_tp24", {"max_weight": 0.50, "tp1_atr": 2.4, "tp2_atr": 4.8}),
            ("gap105_mw50", {"gap_band": [1.05, 5], "max_weight": 0.50}),
            ("gap10_mw47", {"gap_band": [1.0, 5], "max_weight": 0.47}),
        ],
        "second": [
            ("cur", {}),
            ("mw50_s11", {"max_weight": 0.50, "stop_atr": 1.1}),
            ("mw52_s11", {"max_weight": 0.52, "stop_atr": 1.1}),
            ("gap10_mw50_s11", {"gap_band": [1.0, 5], "max_weight": 0.50, "stop_atr": 1.1}),
            ("gap10_mw52_s11", {"gap_band": [1.0, 5], "max_weight": 0.52, "stop_atr": 1.1}),
            ("gap11_mw50", {"gap_band": [1.1, 5], "max_weight": 0.50}),
            ("mw50_tp24", {"max_weight": 0.50, "tp1_atr": 2.4, "tp2_atr": 4.8}),
            ("mw50_ts2", {"max_weight": 0.50, "time_stop": 2}),
            ("mw48_s11", {"max_weight": 0.48, "stop_atr": 1.1}),
            ("gap10_mw48_s11", {"gap_band": [1.0, 5], "max_weight": 0.48, "stop_atr": 1.1}),
        ],
        "dayvol": [
            ("cur", {}),
            ("tp26", {"tp1_atr": 2.6}),
            ("tp26_s12", {"tp1_atr": 2.6, "stop_atr": 1.2}),
            ("tp26_s13", {"tp1_atr": 2.6, "stop_atr": 1.3}),
            ("tp24", {"tp1_atr": 2.4}),
            ("tp25", {"tp1_atr": 2.5}),
            ("tp26_tp2_38", {"tp1_atr": 2.6, "tp2_atr": 3.8}),
            ("tp26_tp2_4", {"tp1_atr": 2.6, "tp2_atr": 4.0}),
            ("s125", {"stop_atr": 1.25}),
            ("s122", {"stop_atr": 1.22}),
            ("mf05_tp26_s125", {"tp1_atr": 2.6, "stop_atr": 1.25}),
            ("chg55_tp26", {"filters": _dv(chg=-5.5), "tp1_atr": 2.6}),
            ("amp35_tp26", {"filters": _dv(amp_lo=3.5), "tp1_atr": 2.6}),
            ("mf07_tp26", {"filters": _dv(mf=0.7), "tp1_atr": 2.6}),
            ("mf08_tp26", {"filters": _dv(mf=0.8), "tp1_atr": 2.6}),
            ("vr13_tp26", {"filters": _dv(vr=1.3), "tp1_atr": 2.6}),
        ],
        "trend": [
            ("cur", {}),
            ("mw22", {"max_weight": 0.22}),
            ("mw23", {"max_weight": 0.23}),
            ("mw24", {"max_weight": 0.24}),
            ("mw22_tp30", {"max_weight": 0.22, "tp1_atr": 3.0, "tp2_atr": 5.5}),
            ("mw23_tp30", {"max_weight": 0.23, "tp1_atr": 3.0, "tp2_atr": 5.5}),
            ("mw24_tp30", {"max_weight": 0.24, "tp1_atr": 3.0, "tp2_atr": 5.5}),
            ("mw22_tp28", {"max_weight": 0.22, "tp1_atr": 2.8, "tp2_atr": 5.0}),
            ("mw24_tp28", {"max_weight": 0.24, "tp1_atr": 2.8, "tp2_atr": 5.0}),
            ("mw25_tp30", {"max_weight": 0.25, "tp1_atr": 3.0, "tp2_atr": 5.5}),
            ("mw25_tp32", {"max_weight": 0.25, "tp1_atr": 3.2, "tp2_atr": 5.5}),
            ("mw23_s17", {"max_weight": 0.23, "stop_atr": 1.7}),
            ("mw24_s17", {"max_weight": 0.24, "stop_atr": 1.7}),
            ("mw22_s17_tp30", {
                "max_weight": 0.22, "stop_atr": 1.7,
                "tp1_atr": 3.0, "tp2_atr": 5.5,
            }),
            ("mw24_s18_tp30", {
                "max_weight": 0.24, "stop_atr": 1.8,
                "tp1_atr": 3.0, "tp2_atr": 5.5,
            }),
            ("mw23_ts9", {"max_weight": 0.23, "time_stop": 9}),
            ("mw24_ts9_tp30", {
                "max_weight": 0.24, "time_stop": 9,
                "tp1_atr": 3.0, "tp2_atr": 5.5,
            }),
            ("mw22_m20_13", {"max_weight": 0.22, "filters": _tr(mom20=13)}),
            ("mw24_vr132", {"max_weight": 0.24, "filters": _tr(vr=1.32)}),
            ("mw23_vr128", {"max_weight": 0.23, "filters": _tr(vr=1.28)}),
            ("mw24_m5_85", {"max_weight": 0.24, "filters": _tr(mom5=8.5)}),
        ],
    }

    out: dict = {"start_last": start_last, "strategies": {}}
    for sid, variants in cands.items():
        base_spec = copy.deepcopy(STRATEGY_MAP[sid])
        base = paper_run(mkt, profile, sid, copy.deepcopy(base_spec), start_last)
        print(
            f"=== {sid} base wr={base['win_rate']:.1f} pnl={base['pnl_pct']:+.2f}% "
            f"dd={base['dd']*100:.1f}% n={base['closed']} ===",
            flush=True,
        )
        rows = []
        for name, patch in variants:
            spec = copy.deepcopy(base_spec)
            spec.update(patch)
            p = paper_run(mkt, profile, sid, spec, start_last)
            rows.append({"name": name, "patch": patch, "paper": p})
            print(
                f"  {name:22} wr={p['win_rate']:5.1f} pnl={p['pnl_pct']:+7.2f}% "
                f"dd={p['dd']*100:5.1f}% n={p['closed']:2d}",
                flush=True,
            )

        # pick: prefer dominating base; else best score among dd<=25 and not much worse wr
        better = [r for r in rows if dominates(r["paper"], base)]
        if better:
            best = max(better, key=lambda r: score(r["paper"]))
        else:
            pool = [
                r for r in rows
                if r["paper"]["dd"] <= 0.25 + 1e-9
                and r["paper"]["win_rate"] + 1e-9 >= base["win_rate"] - 1.0
                and r["paper"]["pnl_pct"] > base["pnl_pct"] + 0.3
                and r["name"] != "cur"
            ]
            best = max(pool, key=lambda r: score(r["paper"])) if pool else None
            if best is None:
                # accept better dd with pnl not much worse
                pool2 = [
                    r for r in rows
                    if r["paper"]["dd"] < base["dd"] - 0.01
                    and r["paper"]["pnl_pct"] + 1.0 >= base["pnl_pct"]
                    and r["paper"]["win_rate"] + 1e-9 >= base["win_rate"] - 0.5
                    and r["name"] != "cur"
                ]
                best = max(pool2, key=lambda r: score(r["paper"])) if pool2 else None

        out["strategies"][sid] = {
            "base": base,
            "best": None if not best else {
                "name": best["name"], "patch": best["patch"], "paper": best["paper"],
            },
            "rows": rows,
        }
        if best:
            bp = best["paper"]
            print(
                f"  BEST {best['name']}: wr {base['win_rate']:.1f}->{bp['win_rate']:.1f} "
                f"pnl {base['pnl_pct']:+.2f}->{bp['pnl_pct']:+.2f} "
                f"dd {base['dd']*100:.1f}->{bp['dd']*100:.1f}",
                flush=True,
            )
        else:
            print("  BEST none", flush=True)

    out["elapsed_sec"] = round(time.monotonic() - t0, 1)
    path = ROOT / "data" / "paper_boost5.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"DONE {out['elapsed_sec']}s -> {path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
