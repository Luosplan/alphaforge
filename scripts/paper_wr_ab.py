"""Paper-first A/B: raise win_rate for all strategies (select→buy→sell).

Primary: paper win_rate↑ with closed trades still happening.
Secondary: paper pnl not collapsing; idle rejected.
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

    paper.MAX_CATCHUP = 50
    acc = paper.empty_account(sid, spec.get("name") or sid, spec)
    acc["last_run"] = start_last
    acc, _ = paper.step(mkt, acc, profile)
    snap = paper.snapshot(mkt, acc)
    sum_ = snap.get("summary") or {}
    stats = snap.get("statistics") or {}
    gv = harness.graduate_verdict(snap)
    return {
        "nav": sum_.get("nav"),
        "pnl_pct": float(sum_.get("pnl_pct") or 0),
        "closed": int(stats.get("closed_count") or 0),
        "win_rate": float(stats.get("win_rate") or 0),
        "positions": len(acc.get("positions") or []),
        "grad": gv.get("action"),
    }


def _limit_filters(*, amt=0.5, ind=2, vr=1.05, extra=None) -> list[dict]:
    out = [
        {"field": "limit_up", "op": "is", "value": True},
        {"field": "amount", "op": ">=", "value": amt},
        {"field": "ind_limit_cnt", "op": ">=", "value": ind},
        {"field": "volratio", "op": ">=", "value": vr},
    ]
    if extra:
        out.extend(extra)
    return out


def _dayvol_filters(**kw) -> list[dict]:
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


def _trend_filters(**kw) -> list[dict]:
    return [
        {"field": "mom5", "op": "<=", "value": kw.get("mom5", 12)},
        {"field": "mom60", "op": "<=", "value": kw.get("mom60", 45)},
        {"field": "volratio", "op": ">=", "value": kw.get("vr", 1.3)},
        {"field": "mom20", "op": ">=", "value": kw.get("mom20", 8)},
        {"field": "above_ma20", "op": "is", "value": True},
        *list(kw.get("extra") or []),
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
    start_last = dates[max(0, len(dates) - 46)]

    candidates = {
        "daban": [
            ("cur", {}),
            ("gap07", {"gap_band": [0.7, 7]}),
            ("gap10", {"gap_band": [1.0, 6]}),
            ("gap12", {"gap_band": [1.2, 5]}),
            ("vr12", {"filters": _limit_filters(vr=1.2)}),
            ("vr15", {"filters": _limit_filters(vr=1.5)}),
            ("ind3", {"filters": _limit_filters(ind=3)}),
            ("top1", {"top_n": 1}),
            ("top2", {"top_n": 2}),
            ("board2", {"pool_limit_min": 2, "pool_limit_max": 2}),
            ("sent3", {"sent_min_top": 3}),
            ("gap07_top2", {"gap_band": [0.7, 7], "top_n": 2}),
            ("gap10_vr12", {"gap_band": [1.0, 6], "filters": _limit_filters(vr=1.2)}),
            ("gap07_ind3", {"gap_band": [0.7, 7], "filters": _limit_filters(ind=3)}),
            ("gap10_top1", {"gap_band": [1.0, 6], "top_n": 1}),
            ("ts3", {"time_stop": 3}),
            ("stop16", {"stop_atr": 1.6}),
            ("gap07_ts3_top2", {"gap_band": [0.7, 7], "time_stop": 3, "top_n": 2}),
            ("gap10_board2", {"gap_band": [1.0, 6], "pool_limit_min": 2, "pool_limit_max": 2}),
        ],
        "second": [
            ("cur", {}),
            ("gap07", {"gap_band": [0.7, 7]}),
            ("gap10", {"gap_band": [1.0, 6]}),
            ("vr12", {"filters": _limit_filters(vr=1.2)}),
            ("ind3", {"filters": _limit_filters(ind=3)}),
            ("top1", {"top_n": 1}),
            ("top2", {"top_n": 2}),
            ("sent3", {"sent_min_top": 3}),
            ("gap07_top2", {"gap_band": [0.7, 7], "top_n": 2}),
            ("gap10_vr12", {"gap_band": [1.0, 6], "filters": _limit_filters(vr=1.2)}),
            ("gap10_top1", {"gap_band": [1.0, 6], "top_n": 1}),
            ("ts3", {"time_stop": 3}),
            ("stop16", {"stop_atr": 1.6}),
            ("gap07_ts3_top2", {"gap_band": [0.7, 7], "time_stop": 3, "top_n": 2}),
            ("amt08", {"filters": _limit_filters(amt=0.8)}),
        ],
        "dayvol": [
            ("cur", {}),
            ("top1", {"top_n": 1}),
            ("chg4", {"filters": _dayvol_filters(chg_lo=-4)}),
            ("chg3", {"filters": _dayvol_filters(chg_lo=-3)}),
            ("vr13", {"filters": _dayvol_filters(vr=1.3)}),
            ("vr15", {"filters": _dayvol_filters(vr=1.5)}),
            ("amp4_9", {"filters": _dayvol_filters(amp_lo=4, amp_hi=9)}),
            ("mf05", {"filters": _dayvol_filters(mf=0.5)}),
            ("mf1", {"filters": _dayvol_filters(mf=1.0)}),
            ("amt12", {"filters": _dayvol_filters(amt=1.2)}),
            ("top1_chg4", {"top_n": 1, "filters": _dayvol_filters(chg_lo=-4)}),
            ("top1_vr13", {"top_n": 1, "filters": _dayvol_filters(vr=1.3)}),
            ("tp1_20", {"tp1_atr": 2.0}),
            ("stop12", {"stop_atr": 1.2}),
            ("chg4_vr13", {"filters": _dayvol_filters(chg_lo=-4, vr=1.3)}),
            ("top1_chg4_vr13", {
                "top_n": 1,
                "filters": _dayvol_filters(chg_lo=-4, vr=1.3),
            }),
        ],
        "trend": [
            ("cur", {}),
            ("ts5", {"time_stop": 5}),
            ("ts4", {"time_stop": 4}),
            ("ts6", {"time_stop": 6}),
            ("stop18", {"stop_atr": 1.8}),
            ("stop16", {"stop_atr": 1.6}),
            ("top2", {"top_n": 2}),
            ("top1", {"top_n": 1}),
            ("mom5_8", {"filters": _trend_filters(mom5=8)}),
            ("mom5_10", {"filters": _trend_filters(mom5=10)}),
            ("vr15", {"filters": _trend_filters(vr=1.5)}),
            ("vr14", {"filters": _trend_filters(vr=1.4)}),
            ("mom20_10", {"filters": _trend_filters(mom20=10)}),
            ("mom20_12", {"filters": _trend_filters(mom20=12)}),
            ("gap_on", {"gap_gate": True}),
            ("ts5_stop18", {"time_stop": 5, "stop_atr": 1.8}),
            ("ts5_top2", {"time_stop": 5, "top_n": 2}),
            ("ts5_mom5_10", {"time_stop": 5, "filters": _trend_filters(mom5=10)}),
            ("ts5_vr15_top2", {
                "time_stop": 5, "top_n": 2,
                "filters": _trend_filters(vr=1.5),
            }),
            ("ts4_stop18_top2", {"time_stop": 4, "stop_atr": 1.8, "top_n": 2}),
            ("ts5_mom5_8_vr14", {
                "time_stop": 5,
                "filters": _trend_filters(mom5=8, vr=1.4),
            }),
            ("weak_off", {"weak_participate": False}),
            ("ma60", {"market_ma": 60}),
        ],
    }

    out: dict = {"start_last": start_last, "strategies": {}}
    for sid, variants in candidates.items():
        base = copy.deepcopy(STRATEGY_MAP[sid])
        base_p = paper_run(mkt, profile, sid, copy.deepcopy(base), start_last)
        rows = []
        print(f"=== {sid} base wr={base_p['win_rate']} closed={base_p['closed']} "
              f"pnl={base_p['pnl_pct']:+.2f}% ===", flush=True)
        min_closed = 2 if sid in ("daban", "second") else 8
        for name, patch in variants:
            spec = copy.deepcopy(base)
            spec.update(patch)
            p = paper_run(mkt, profile, sid, spec, start_last)
            row = {"name": name, "patch": patch, "paper": p}
            rows.append(row)
            tag = ""
            if p["closed"] >= min_closed and p["win_rate"] > base_p["win_rate"] + 1e-9:
                if p["pnl_pct"] + 0.5 >= base_p["pnl_pct"]:
                    tag = " WR+"
                else:
                    tag = " WR+(pnl↓)"
            print(
                f"  {name:18} wr={p['win_rate']:5.1f} closed={p['closed']:2d} "
                f"pnl={p['pnl_pct']:+6.2f}%{tag}",
                flush=True,
            )

        # best: wr↑, closed enough, prefer pnl not worse than base-1pp
        lifted = [
            r for r in rows
            if r["paper"]["closed"] >= min_closed
            and r["paper"]["win_rate"] > base_p["win_rate"] + 1e-9
        ]
        if lifted:
            best = max(
                lifted,
                key=lambda r: (
                    r["paper"]["win_rate"],
                    r["paper"]["pnl_pct"],
                    r["paper"]["closed"],
                ),
            )
        else:
            # soft: wr↑ even if pnl dips a bit
            soft = [
                r for r in rows
                if r["paper"]["closed"] >= min_closed
                and r["paper"]["win_rate"] > base_p["win_rate"] + 1e-9
                and r["paper"]["pnl_pct"] + 3.0 >= base_p["pnl_pct"]
            ]
            best = max(soft, key=lambda r: (r["paper"]["win_rate"], r["paper"]["pnl_pct"])) if soft else None

        out["strategies"][sid] = {
            "base": base_p,
            "min_closed": min_closed,
            "rows": rows,
            "best": None if not best else {
                "name": best["name"], "patch": best["patch"], "paper": best["paper"],
            },
        }
        if best:
            print(
                f"  BEST {best['name']} wr {base_p['win_rate']:.1f}→{best['paper']['win_rate']:.1f} "
                f"pnl {base_p['pnl_pct']:+.2f}→{best['paper']['pnl_pct']:+.2f}",
                flush=True,
            )
        else:
            print("  BEST none", flush=True)

    out["elapsed_sec"] = round(time.monotonic() - t0, 1)
    path = ROOT / "data" / "paper_wr_ab.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"DONE {out['elapsed_sec']}s -> {path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
