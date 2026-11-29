"""Paper boost round2: raise pnl/wr and crush drawdown (select→buy→sell).

Score prefers: higher wr, higher pnl, lower max drawdown; idle rejected.
Window ~80 trading days to match current lab catch-up.
"""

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
        "nav": sum_.get("nav"),
        "pnl_pct": float(sum_.get("pnl_pct") or 0),
        "closed": int(stats.get("closed_count") or 0),
        "win_rate": float(stats.get("win_rate") or 0),
        "dd": dd,
        "positions": len(acc.get("positions") or []),
        "grad": gv.get("action"),
        "grad_reason": gv.get("reason"),
    }


def better(base: dict, cand: dict, *, min_closed: int) -> bool:
    if cand["closed"] < min_closed:
        return False
    # must not worsen wr beyond tiny noise; prefer dd cut and pnl lift
    if cand["win_rate"] + 0.05 < base["win_rate"]:
        return False
    # reject if dd much worse
    if cand["dd"] > base["dd"] + 0.02:
        return False
    # accept if pnl up and (wr up or dd down), or wr up with pnl not collapsing
    pnl_up = cand["pnl_pct"] > base["pnl_pct"] + 0.2
    wr_up = cand["win_rate"] > base["win_rate"] + 0.2
    dd_down = cand["dd"] < base["dd"] - 0.01
    if pnl_up and (wr_up or dd_down or cand["win_rate"] + 1e-9 >= base["win_rate"]):
        return True
    if wr_up and cand["pnl_pct"] + 1.0 >= base["pnl_pct"] and (dd_down or cand["dd"] <= base["dd"] + 0.005):
        return True
    if dd_down and cand["pnl_pct"] + 0.5 >= base["pnl_pct"] and cand["win_rate"] + 1e-9 >= base["win_rate"]:
        return True
    return False


def rank_key(p: dict) -> tuple:
    # prioritize dd under 25, then pnl, then wr, then closed
    dd_pen = max(0.0, p["dd"] - 0.25) * 100
    return (p["pnl_pct"] - dd_pen * 2, p["win_rate"], -p["dd"], p["closed"])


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
        {"field": "mom20", "op": ">=", "value": kw.get("mom20", 10)},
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
            ("gap10", {"gap_band": [1.0, 6]}),
            ("gap12", {"gap_band": [1.2, 5]}),
            ("vr14", {"filters": _lim(vr=1.4)}),
            ("vr15", {"filters": _lim(vr=1.5)}),
            ("ind3", {"filters": _lim(ind=3)}),
            ("stop15", {"stop_atr": 1.5}),
            ("stop14", {"stop_atr": 1.4}),
            ("ts3", {"time_stop": 3}),
            ("ts3_s15", {"time_stop": 3, "stop_atr": 1.5}),
            ("gap10_s15", {"gap_band": [1.0, 6], "stop_atr": 1.5}),
            ("gap12_vr14", {"gap_band": [1.2, 5], "filters": _lim(vr=1.4)}),
            ("gap12_ts3_s15", {"gap_band": [1.2, 5], "time_stop": 3, "stop_atr": 1.5}),
            ("tp1_18", {"tp1_atr": 1.8, "tp2_atr": 3.5}),
            ("tp_tight", {"tp1_atr": 1.8, "tp2_atr": 3.0, "time_stop": 3}),
            ("amt08", {"filters": _lim(amt=0.8)}),
            ("gap10_vr14_s15", {
                "gap_band": [1.0, 6], "stop_atr": 1.5,
                "filters": _lim(vr=1.4),
            }),
            ("sent3_gap10", {"sent_min_top": 3, "gap_band": [1.0, 6]}),
        ],
        "second": [
            ("cur", {}),
            ("top1", {"top_n": 1}),
            ("gap10", {"gap_band": [1.0, 6]}),
            ("gap12", {"gap_band": [1.2, 5]}),
            ("vr14", {"filters": _lim(vr=1.4)}),
            ("stop15", {"stop_atr": 1.5}),
            ("ts3", {"time_stop": 3}),
            ("ts3_s15", {"time_stop": 3, "stop_atr": 1.5}),
            ("top1_gap10", {"top_n": 1, "gap_band": [1.0, 6]}),
            ("top1_s15", {"top_n": 1, "stop_atr": 1.5}),
            ("top1_gap12_s15", {"top_n": 1, "gap_band": [1.2, 5], "stop_atr": 1.5}),
            ("gap10_vr14", {"gap_band": [1.0, 6], "filters": _lim(vr=1.4)}),
            ("tp_tight", {"tp1_atr": 1.8, "tp2_atr": 3.0, "time_stop": 3}),
            ("top1_tp_tight", {
                "top_n": 1, "tp1_atr": 1.8, "tp2_atr": 3.0, "time_stop": 3, "stop_atr": 1.5,
            }),
            ("ind3_top1", {"top_n": 1, "filters": _lim(ind=3)}),
        ],
        "dayvol": [
            ("cur", {}),
            ("top2", {"top_n": 2}),
            ("top2_mf08", {"top_n": 2, "filters": _dv(mf=0.8)}),
            ("top2_vr13", {"top_n": 2, "filters": _dv(vr=1.3)}),
            ("top2_chg4", {"top_n": 2, "filters": _dv(chg=-4)}),
            ("mf08", {"filters": _dv(mf=0.8)}),
            ("mf1", {"filters": _dv(mf=1.0)}),
            ("vr13", {"filters": _dv(vr=1.3)}),
            ("vr14", {"filters": _dv(vr=1.4)}),
            ("chg4", {"filters": _dv(chg=-4)}),
            ("amp35_9", {"filters": _dv(amp_lo=3.5, amp_hi=9)}),
            ("tp1_20", {"tp1_atr": 2.0}),
            ("stop12", {"stop_atr": 1.2}),
            ("top2_mf05_vr13", {"top_n": 2, "filters": _dv(mf=0.5, vr=1.3)}),
            ("top2_mf08_chg4", {"top_n": 2, "filters": _dv(mf=0.8, chg=-4)}),
            ("mf0_top2", {"top_n": 2, "filters": _dv(mf=0)}),
            ("ts3", {"time_stop": 3}),
            ("top2_ts3_mf08", {"top_n": 2, "time_stop": 3, "filters": _dv(mf=0.8)}),
        ],
        "trend": [
            ("cur", {}),
            ("top2", {"top_n": 2}),
            ("top1", {"top_n": 1}),
            ("ts5", {"time_stop": 5}),
            ("ts6", {"time_stop": 6}),
            ("stop18", {"stop_atr": 1.8}),
            ("stop16", {"stop_atr": 1.6}),
            ("mom5_8", {"filters": _tr(mom5=8)}),
            ("mom5_7", {"filters": _tr(mom5=7)}),
            ("mom20_12", {"filters": _tr(mom20=12)}),
            ("vr14", {"filters": _tr(vr=1.4)}),
            ("vr15", {"filters": _tr(vr=1.5)}),
            ("top2_ts5", {"top_n": 2, "time_stop": 5}),
            ("top2_ts5_s18", {"top_n": 2, "time_stop": 5, "stop_atr": 1.8}),
            ("top2_mom5_8", {"top_n": 2, "filters": _tr(mom5=8)}),
            ("top2_ts6_mom5_8", {"top_n": 2, "time_stop": 6, "filters": _tr(mom5=8)}),
            ("top1_ts5_s18", {"top_n": 1, "time_stop": 5, "stop_atr": 1.8}),
            ("top2_ts5_mom5_8_s18", {
                "top_n": 2, "time_stop": 5, "stop_atr": 1.8,
                "filters": _tr(mom5=8),
            }),
            ("top2_ts5_m20_12", {
                "top_n": 2, "time_stop": 5,
                "filters": _tr(mom5=8, mom20=12),
            }),
            ("mom60_35", {"filters": _tr(mom60=35)}),
            ("top2_ts5_vr14", {
                "top_n": 2, "time_stop": 5,
                "filters": _tr(vr=1.4, mom5=8),
            }),
            ("weak_half_ts5", {"time_stop": 5, "top_n": 2, "stop_atr": 1.8}),
        ],
    }

    out: dict = {"start_last": start_last, "strategies": {}}
    for sid, variants in cands.items():
        base_spec = copy.deepcopy(STRATEGY_MAP[sid])
        base = paper_run(mkt, profile, sid, copy.deepcopy(base_spec), start_last)
        min_closed = 4 if sid in ("daban", "second", "dayvol") else 12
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
            ok = better(base, p, min_closed=min_closed)
            row = {"name": name, "patch": patch, "paper": p, "ok": ok}
            rows.append(row)
            tag = " OK" if ok else ""
            print(
                f"  {name:22} wr={p['win_rate']:5.1f} pnl={p['pnl_pct']:+7.2f}% "
                f"dd={p['dd']*100:5.1f}% n={p['closed']:2d}{tag}",
                flush=True,
            )
            if ok and (best is None or rank_key(p) > rank_key(best["paper"])):
                best = row
        # if nothing passes strict better(), take best rank among wr not down & closed ok
        if best is None:
            pool = [
                r for r in rows
                if r["paper"]["closed"] >= min_closed
                and r["paper"]["win_rate"] + 0.05 >= base["win_rate"]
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
                f"dd {base['dd']*100:.1f}→{bp['dd']*100:.1f}",
                flush=True,
            )
        else:
            print("  BEST none", flush=True)

    out["elapsed_sec"] = round(time.monotonic() - t0, 1)
    path = ROOT / "data" / "paper_boost2.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"DONE {out['elapsed_sec']}s -> {path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
