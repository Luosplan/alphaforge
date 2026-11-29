"""Paper boost A/B: raise pnl + win_rate with real select→buy→sell.

Uses ~80 trading-day catch-up for thicker sample (board strategies starve
on 45d cold window). Score = prefer wr↑ and pnl↑; reject idle.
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

CATCHUP = 80


def paper_run(mkt, profile, sid: str, spec: dict, start_last: str) -> dict:
    from alphaforge_engine import paper

    paper.MAX_CATCHUP = CATCHUP
    acc = paper.empty_account(sid, spec.get("name") or sid, spec)
    acc["last_run"] = start_last
    acc, _ = paper.step(mkt, acc, profile)
    snap = paper.snapshot(mkt, acc)
    sum_ = snap.get("summary") or {}
    stats = snap.get("statistics") or {}
    return {
        "nav": sum_.get("nav"),
        "pnl_pct": float(sum_.get("pnl_pct") or 0),
        "closed": int(stats.get("closed_count") or 0),
        "win_rate": float(stats.get("win_rate") or 0),
        "positions": len(acc.get("positions") or []),
    }


def _lim(*, amt=0.5, ind=2, vr=1.2) -> list[dict]:
    return [
        {"field": "limit_up", "op": "is", "value": True},
        {"field": "amount", "op": ">=", "value": amt},
        {"field": "ind_limit_cnt", "op": ">=", "value": ind},
        {"field": "volratio", "op": ">=", "value": vr},
    ]


def _dv(**kw) -> list[dict]:
    return [
        {"field": "amp5", "op": ">=", "value": kw.get("amp_lo", 3.0)},
        {"field": "amp5", "op": "<=", "value": kw.get("amp_hi", 10)},
        {"field": "amount", "op": ">=", "value": kw.get("amt", 0.8)},
        {"field": "change_pct", "op": "<", "value": 0},
        {"field": "change_pct", "op": ">=", "value": kw.get("chg_lo", -6)},
        {"field": "volratio", "op": ">=", "value": kw.get("vr", 1.2)},
        {"field": "mainflow", "op": ">", "value": kw.get("mf", 0)},
        {"field": "above_ma20", "op": "is", "value": True},
        {"field": "limit_up", "op": "is", "value": False},
        *list(kw.get("extra") or []),
    ]


def _tr(**kw) -> list[dict]:
    return [
        {"field": "mom5", "op": "<=", "value": kw.get("mom5", 10)},
        {"field": "mom60", "op": "<=", "value": kw.get("mom60", 45)},
        {"field": "volratio", "op": ">=", "value": kw.get("vr", 1.3)},
        {"field": "mom20", "op": ">=", "value": kw.get("mom20", 10)},
        {"field": "above_ma20", "op": "is", "value": True},
        *list(kw.get("extra") or []),
    ]


def better(base: dict, cand: dict, min_closed: int) -> bool:
    if cand["closed"] < min_closed:
        return False
    # must not lose wr; must raise pnl or wr
    if cand["win_rate"] + 1e-9 < base["win_rate"]:
        return False
    if cand["pnl_pct"] + 1e-9 < base["pnl_pct"] and cand["win_rate"] <= base["win_rate"] + 1e-9:
        return False
    return (
        cand["pnl_pct"] > base["pnl_pct"] + 1e-9
        or cand["win_rate"] > base["win_rate"] + 1e-9
    )


def main() -> int:
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_api.deps import store

    t0 = time.monotonic()
    reset_market()
    mkt = get_market()
    profile = store().profile()
    dates = [d.isoformat() for d in mkt.dates]
    start_last = dates[max(0, len(dates) - (CATCHUP - 1))]

    candidates = {
        "daban": [
            ("cur", {}),
            ("top1", {"top_n": 1}),
            ("top1_gap10", {"top_n": 1, "gap_band": [1.0, 6]}),
            ("top1_gap12", {"top_n": 1, "gap_band": [1.2, 5]}),
            ("top1_vr15", {"top_n": 1, "filters": _lim(vr=1.5)}),
            ("top1_amt08", {"top_n": 1, "filters": _lim(amt=0.8)}),
            ("gap12", {"gap_band": [1.2, 5]}),
            ("gap15", {"gap_band": [1.5, 5]}),
            ("vr15", {"filters": _lim(vr=1.5)}),
            ("vr13", {"filters": _lim(vr=1.3)}),
            ("ind3_vr12", {"filters": _lim(ind=3)}),
            ("top1_ts5", {"top_n": 1, "time_stop": 5}),
            ("top1_ts3", {"top_n": 1, "time_stop": 3}),
            ("top1_tp45", {"top_n": 1, "tp2_atr": 4.5, "tp1_atr": 2.2}),
            ("top1_stop16", {"top_n": 1, "stop_atr": 1.6}),
            ("sent2_top1_gap10", {"top_n": 1, "gap_band": [1.0, 6]}),
            ("mpi1_top2", {"max_per_industry": 1, "top_n": 2}),
            ("top1_gap10_ts5", {"top_n": 1, "gap_band": [1.0, 6], "time_stop": 5}),
        ],
        "second": [
            ("cur", {}),
            ("top1", {"top_n": 1}),
            ("top1_gap10", {"top_n": 1, "gap_band": [1.0, 6]}),
            ("top1_gap12", {"top_n": 1, "gap_band": [1.2, 5]}),
            ("top1_vr15", {"top_n": 1, "filters": _lim(vr=1.5)}),
            ("gap12", {"gap_band": [1.2, 5]}),
            ("vr15", {"filters": _lim(vr=1.5)}),
            ("vr13", {"filters": _lim(vr=1.3)}),
            ("top1_ts5", {"top_n": 1, "time_stop": 5}),
            ("top1_ts3", {"top_n": 1, "time_stop": 3}),
            ("top1_stop16", {"top_n": 1, "stop_atr": 1.6}),
            ("top1_gap10_ts5", {"top_n": 1, "gap_band": [1.0, 6], "time_stop": 5}),
            ("amt08", {"filters": _lim(amt=0.8)}),
            ("top1_amt08", {"top_n": 1, "filters": _lim(amt=0.8)}),
        ],
        "dayvol": [
            ("cur", {}),
            ("chg4", {"filters": _dv(chg_lo=-4)}),
            ("chg35", {"filters": _dv(chg_lo=-3.5)}),
            ("vr125", {"filters": _dv(vr=1.25)}),
            ("vr13", {"filters": _dv(vr=1.3)}),
            ("mf02", {"filters": _dv(mf=0.2)}),
            ("mf05", {"filters": _dv(mf=0.5)}),
            ("amp35_9", {"filters": _dv(amp_lo=3.5, amp_hi=9)}),
            ("amt10", {"filters": _dv(amt=1.0)}),
            ("tp1_21", {"tp1_atr": 2.1}),
            ("tp1_25", {"tp1_atr": 2.5}),
            ("stop12", {"stop_atr": 1.2}),
            ("ts3", {"time_stop": 3}),
            ("chg4_vr125", {"filters": _dv(chg_lo=-4, vr=1.25)}),
            ("chg4_mf02", {"filters": _dv(chg_lo=-4, mf=0.2)}),
            ("mom20_0", {"filters": _dv(extra=[
                {"field": "mom20", "op": ">=", "value": 0},
            ])}),
            ("mom5_m5", {"filters": _dv(extra=[
                {"field": "mom5", "op": ">=", "value": -5},
            ])}),
            ("chg4_mom5", {"filters": _dv(chg_lo=-4, extra=[
                {"field": "mom5", "op": ">=", "value": -5},
            ])}),
        ],
        "trend": [
            ("cur", {}),
            ("mom5_8", {"filters": _tr(mom5=8)}),
            ("mom5_9", {"filters": _tr(mom5=9)}),
            ("m20_12", {"filters": _tr(mom20=12)}),
            ("m20_15", {"filters": _tr(mom20=15)}),
            ("mom5_8_m20_12", {"filters": _tr(mom5=8, mom20=12)}),
            ("mom5_8_m20_10", {"filters": _tr(mom5=8, mom20=10)}),
            ("mom5_9_m20_12", {"filters": _tr(mom5=9, mom20=12)}),
            ("vr14", {"filters": _tr(vr=1.4)}),
            ("vr15", {"filters": _tr(vr=1.5)}),
            ("ts6", {"time_stop": 6}),
            ("ts5", {"time_stop": 5}),
            ("ts7", {"time_stop": 7}),
            ("stop18", {"stop_atr": 1.8}),
            ("stop20", {"stop_atr": 2.0}),
            ("top2", {"top_n": 2}),
            ("mom5_8_ts6", {"time_stop": 6, "filters": _tr(mom5=8)}),
            ("mom5_8_m20_12_ts6", {
                "time_stop": 6, "filters": _tr(mom5=8, mom20=12),
            }),
            ("mom5_8_m20_12_top2", {
                "top_n": 2, "filters": _tr(mom5=8, mom20=12),
            }),
            ("mom5_8_m20_12_s18", {
                "stop_atr": 1.8, "filters": _tr(mom5=8, mom20=12),
            }),
            ("mom5_8_vr14", {"filters": _tr(mom5=8, vr=1.4)}),
            ("mom5_9_m20_12_ts6", {
                "time_stop": 6, "filters": _tr(mom5=9, mom20=12),
            }),
            ("mom5_8_m20_15", {"filters": _tr(mom5=8, mom20=15)}),
            ("dh_filter", {"filters": _tr(extra=[
                {"field": "dist_high", "op": ">=", "value": -20},
            ])}),
        ],
    }

    out: dict = {"start_last": start_last, "catchup": CATCHUP, "strategies": {}}
    for sid, variants in candidates.items():
        base_spec = copy.deepcopy(STRATEGY_MAP[sid])
        base_p = paper_run(mkt, profile, sid, copy.deepcopy(base_spec), start_last)
        min_closed = 2 if sid in ("daban", "second") else 8
        rows = []
        print(
            f"=== {sid} base wr={base_p['win_rate']:.1f} closed={base_p['closed']} "
            f"pnl={base_p['pnl_pct']:+.2f}% (catchup={CATCHUP}) ===",
            flush=True,
        )
        best = None
        for name, patch in variants:
            spec = copy.deepcopy(base_spec)
            spec.update(patch)
            p = paper_run(mkt, profile, sid, spec, start_last)
            row = {"name": name, "patch": patch, "paper": p}
            rows.append(row)
            ok = better(base_p, p, min_closed)
            tag = " LIFT" if ok else ""
            print(
                f"  {name:24} wr={p['win_rate']:5.1f} closed={p['closed']:2d} "
                f"pnl={p['pnl_pct']:+7.2f}%{tag}",
                flush=True,
            )
            if ok:
                if best is None or (
                    p["pnl_pct"], p["win_rate"], p["closed"]
                ) > (
                    best["paper"]["pnl_pct"], best["paper"]["win_rate"], best["paper"]["closed"]
                ):
                    best = row

        out["strategies"][sid] = {
            "base": base_p,
            "min_closed": min_closed,
            "rows": rows,
            "best": None if not best else {
                "name": best["name"], "patch": best["patch"], "paper": best["paper"],
            },
        }
        if best:
            b, p = base_p, best["paper"]
            print(
                f"  BEST {best['name']}: wr {b['win_rate']:.1f}→{p['win_rate']:.1f} "
                f"pnl {b['pnl_pct']:+.2f}→{p['pnl_pct']:+.2f} closed {b['closed']}→{p['closed']}",
                flush=True,
            )
        else:
            print("  BEST none", flush=True)

    out["elapsed_sec"] = round(time.monotonic() - t0, 1)
    path = ROOT / "data" / "paper_boost_ab.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"DONE {out['elapsed_sec']}s -> {path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
