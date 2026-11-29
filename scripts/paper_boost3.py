"""Paper boost3: raise pnl/wr while cutting drawdown; more closed for thin strategies."""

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
    # worst trade pnl_pct
    worst = 0.0
    for t in acc.get("trades") or []:
        if (t.get("side") or "").lower() not in ("sell", "s", "trim"):
            continue
        pct = t.get("pnl_pct")
        if pct is not None:
            worst = min(worst, float(pct))
    return {
        "nav": sum_.get("nav"),
        "pnl_pct": float(sum_.get("pnl_pct") or 0),
        "closed": int(stats.get("closed_count") or 0),
        "win_rate": float(stats.get("win_rate") or 0),
        "dd": dd,
        "worst_pct": worst,
        "grad": gv.get("action"),
        "grad_reason": gv.get("reason"),
    }


def rank_key(p: dict) -> tuple:
    # hard prefer dd<=25, then pnl, wr, closed
    under = 1 if p["dd"] <= 0.25 + 1e-9 else 0
    dd_pen = max(0.0, p["dd"] - 0.25) * 80
    return (under, p["pnl_pct"] - dd_pen, p["win_rate"], p["closed"], -p["dd"])


def ok_lift(base: dict, cand: dict, *, min_closed: int) -> bool:
    if cand["closed"] < min_closed:
        return False
    if cand["win_rate"] + 0.1 < base["win_rate"]:
        return False
    # allow small wr noise if dd/pnl much better
    pnl_up = cand["pnl_pct"] > base["pnl_pct"] + 0.3
    wr_up = cand["win_rate"] > base["win_rate"] + 0.2
    dd_down = cand["dd"] < base["dd"] - 0.015
    if cand["dd"] > base["dd"] + 0.03 and not (pnl_up and wr_up):
        return False
    if pnl_up and cand["win_rate"] + 1e-9 >= base["win_rate"] - 0.05:
        return True
    if wr_up and cand["pnl_pct"] + 1.0 >= base["pnl_pct"]:
        return True
    if dd_down and cand["pnl_pct"] + 0.5 >= base["pnl_pct"] and cand["win_rate"] + 1e-9 >= base["win_rate"] - 0.05:
        return True
    return False


def _lim(*, amt=0.5, ind=2, vr=1.2):
    return [
        {"field": "limit_up", "op": "is", "value": True},
        {"field": "amount", "op": ">=", "value": amt},
        {"field": "ind_limit_cnt", "op": ">=", "value": ind},
        {"field": "volratio", "op": ">=", "value": vr},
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


def _tr(**kw):
    return [
        {"field": "mom5", "op": "<=", "value": kw.get("mom5", 9)},
        {"field": "mom60", "op": "<=", "value": kw.get("mom60", 45)},
        {"field": "volratio", "op": ">=", "value": kw.get("vr", 1.3)},
        {"field": "mom20", "op": ">=", "value": kw.get("mom20", 12)},
        {"field": "above_ma20", "op": "is", "value": True},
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
            ("gap15", {"gap_band": [1.5, 5]}),
            ("gap18", {"gap_band": [1.8, 4.5]}),
            ("gap12_5", {"gap_band": [1.2, 4]}),
            ("s12", {"stop_atr": 1.2}),
            ("s13", {"stop_atr": 1.3}),
            ("ts2", {"time_stop": 2}),
            ("ts2_s12", {"time_stop": 2, "stop_atr": 1.2}),
            ("gap15_ts2_s12", {"gap_band": [1.5, 5], "time_stop": 2, "stop_atr": 1.2}),
            ("gap15_ts3_s12", {"gap_band": [1.5, 5], "time_stop": 3, "stop_atr": 1.2}),
            ("vr14", {"filters": _lim(vr=1.4)}),
            ("vr15", {"filters": _lim(vr=1.5)}),
            ("amt08", {"filters": _lim(amt=0.8)}),
            ("tp16_30", {"tp1_atr": 1.6, "tp2_atr": 3.0}),
            ("gap15_tp16", {"gap_band": [1.5, 5], "tp1_atr": 1.6, "tp2_atr": 3.0}),
            ("sent3", {"sent_min_top": 3}),
            ("sent3_gap15", {"sent_min_top": 3, "gap_band": [1.5, 5]}),
            # more trades: top2 with stricter entry
            ("top2_gap15", {"top_n": 2, "gap_band": [1.5, 5]}),
            ("top2_gap15_s12", {"top_n": 2, "gap_band": [1.5, 5], "stop_atr": 1.2}),
            ("top2_vr15_ts2", {"top_n": 2, "time_stop": 2, "filters": _lim(vr=1.5)}),
            ("gap15_ts2_s12_tp16", {
                "gap_band": [1.5, 5], "time_stop": 2, "stop_atr": 1.2,
                "tp1_atr": 1.6, "tp2_atr": 3.0,
            }),
        ],
        "second": [
            ("cur", {}),
            ("gap15", {"gap_band": [1.5, 5]}),
            ("gap18", {"gap_band": [1.8, 4.5]}),
            ("s12", {"stop_atr": 1.2}),
            ("s13", {"stop_atr": 1.3}),
            ("ts2", {"time_stop": 2}),
            ("ts2_s12", {"time_stop": 2, "stop_atr": 1.2}),
            ("gap15_ts2_s12", {"gap_band": [1.5, 5], "time_stop": 2, "stop_atr": 1.2}),
            ("gap15_ts3_s12", {"gap_band": [1.5, 5], "time_stop": 3, "stop_atr": 1.2}),
            ("vr14", {"filters": _lim(vr=1.4)}),
            ("tp16_30", {"tp1_atr": 1.6, "tp2_atr": 3.0}),
            ("top2_gap15", {"top_n": 2, "gap_band": [1.5, 5]}),
            ("top2_gap15_s12_ts2", {
                "top_n": 2, "gap_band": [1.5, 5], "time_stop": 2, "stop_atr": 1.2,
            }),
            ("gap15_ts2_s12_tp16", {
                "gap_band": [1.5, 5], "time_stop": 2, "stop_atr": 1.2,
                "tp1_atr": 1.6, "tp2_atr": 3.0,
            }),
            ("s14", {"stop_atr": 1.4}),
            ("gap12_ts2_s12", {"gap_band": [1.2, 5], "time_stop": 2, "stop_atr": 1.2}),
        ],
        "dayvol": [
            ("cur", {}),
            ("top2_mf1", {"top_n": 2, "filters": _dv(mf=1.0)}),
            ("top2_mf12", {"top_n": 2, "filters": _dv(mf=1.2)}),
            ("top2_vr14", {"top_n": 2, "filters": _dv(vr=1.4, mf=0.8)}),
            ("top2_chg35", {"top_n": 2, "filters": _dv(chg=-3.5, mf=0.8)}),
            ("top2_mf08_vr13_chg4", {"top_n": 2, "filters": _dv(mf=0.8, vr=1.3, chg=-4)}),
            ("mf0_top1", {"filters": _dv(mf=0)}),
            ("mf03", {"filters": _dv(mf=0.3)}),
            ("vr11", {"filters": _dv(vr=1.1, mf=0.5)}),
            ("amp28", {"filters": _dv(amp_lo=2.8, mf=0.5)}),
            ("amt06", {"filters": _dv(amt=0.6, mf=0.5)}),
            ("top2_mf05_vr12", {"top_n": 2, "filters": _dv(mf=0.5, vr=1.2)}),
            ("tp1_18", {"tp1_atr": 1.8}),
            ("tp1_26", {"tp1_atr": 2.6}),
            ("stop11", {"stop_atr": 1.1}),
            ("loose_quality", {
                "top_n": 2,
                "filters": _dv(mf=0.3, vr=1.15, chg=-5, amp_lo=2.8),
            }),
        ],
        "trend": [
            ("cur", {}),
            ("top1", {"top_n": 1}),
            ("top1_s18", {"top_n": 1, "stop_atr": 1.8}),
            ("top1_ts5_s18", {"top_n": 1, "time_stop": 5, "stop_atr": 1.8}),
            ("top1_ts6", {"top_n": 1, "time_stop": 6}),
            ("s18", {"stop_atr": 1.8}),
            ("s16", {"stop_atr": 1.6}),
            ("ts5", {"time_stop": 5}),
            ("ts6", {"time_stop": 6}),
            ("ts5_s18", {"time_stop": 5, "stop_atr": 1.8}),
            ("mom5_8", {"filters": _tr(mom5=8)}),
            ("mom5_7", {"filters": _tr(mom5=7)}),
            ("mom20_14", {"filters": _tr(mom20=14)}),
            ("vr14", {"filters": _tr(vr=1.4)}),
            ("top1_m20_14", {"top_n": 1, "filters": _tr(mom20=14)}),
            ("top1_m5_8_s18", {"top_n": 1, "stop_atr": 1.8, "filters": _tr(mom5=8)}),
            ("top2_ts5_s18", {"top_n": 2, "time_stop": 5, "stop_atr": 1.8}),
            ("top2_m5_8", {"filters": _tr(mom5=8)}),
            ("top1_ts5_m5_8_s18", {
                "top_n": 1, "time_stop": 5, "stop_atr": 1.8,
                "filters": _tr(mom5=8),
            }),
            ("top2_ts6_s18_m5_8", {
                "top_n": 2, "time_stop": 6, "stop_atr": 1.8,
                "filters": _tr(mom5=8),
            }),
            ("mom60_30", {"filters": _tr(mom60=30)}),
            ("top1_mom60_30_s18", {
                "top_n": 1, "stop_atr": 1.8, "filters": _tr(mom60=30),
            }),
        ],
    }

    out: dict = {"start_last": start_last, "strategies": {}}
    for sid, variants in cands.items():
        base_spec = copy.deepcopy(STRATEGY_MAP[sid])
        base = paper_run(mkt, profile, sid, copy.deepcopy(base_spec), start_last)
        min_closed = 4 if sid != "trend" else 12
        print(
            f"=== {sid} base wr={base['win_rate']:.1f} pnl={base['pnl_pct']:+.2f}% "
            f"dd={base['dd']*100:.1f}% n={base['closed']} ===",
            flush=True,
        )
        rows = []
        best = None
        for name, patch in variants:
            spec = copy.deepcopy(base_spec)
            spec.update(patch)
            p = paper_run(mkt, profile, sid, spec, start_last)
            lift = ok_lift(base, p, min_closed=min_closed)
            row = {"name": name, "patch": patch, "paper": p, "ok": lift}
            rows.append(row)
            tag = " OK" if lift else ""
            print(
                f"  {name:24} wr={p['win_rate']:5.1f} pnl={p['pnl_pct']:+7.2f}% "
                f"dd={p['dd']*100:5.1f}% n={p['closed']:2d}{tag}",
                flush=True,
            )
            if lift and (best is None or rank_key(p) > rank_key(best["paper"])):
                best = row
        if best is None:
            pool = [
                r for r in rows
                if r["paper"]["closed"] >= min_closed
                and rank_key(r["paper"]) > rank_key(base)
            ]
            if pool:
                best = max(pool, key=lambda r: rank_key(r["paper"]))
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
                f"  BEST {best['name']}: wr {base['win_rate']:.1f}→{bp['win_rate']:.1f} "
                f"pnl {base['pnl_pct']:+.2f}→{bp['pnl_pct']:+.2f} "
                f"dd {base['dd']*100:.1f}→{bp['dd']*100:.1f} n {base['closed']}→{bp['closed']}",
                flush=True,
            )
        else:
            print("  BEST none", flush=True)

    out["elapsed_sec"] = round(time.monotonic() - t0, 1)
    path = ROOT / "data" / "paper_boost3.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"DONE {out['elapsed_sec']}s -> {path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
