"""Paper boost4: jointly lift pnl + win_rate while keeping drawdown under control.

Primary score (live-path):
  prefer dd<=25, then higher pnl, higher wr, more closed.
Reject idle / wr collapse / dd blow-ups.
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
        "pnl_pct": float(sum_.get("pnl_pct") or 0),
        "closed": int(stats.get("closed_count") or 0),
        "win_rate": float(stats.get("win_rate") or 0),
        "dd": dd,
        "nav": sum_.get("nav"),
        "grad": gv.get("action"),
        "grad_reason": gv.get("reason"),
    }


def rank_key(p: dict) -> tuple:
    under = 1 if p["dd"] <= 0.25 + 1e-9 else 0
    # soft dd penalty above 25; reward pnl and wr
    dd_pen = max(0.0, p["dd"] - 0.25) * 100
    return (
        under,
        p["pnl_pct"] - dd_pen,
        p["win_rate"],
        p["closed"],
        -p["dd"],
    )


def is_lift(base: dict, cand: dict, *, min_closed: int) -> bool:
    if cand["closed"] < min_closed:
        return False
    # don't let wr fall hard
    if cand["win_rate"] + 0.5 < base["win_rate"]:
        return False
    # don't let dd explode
    if cand["dd"] > max(base["dd"], 0.25) + 0.03:
        return False
    pnl_up = cand["pnl_pct"] > base["pnl_pct"] + 0.4
    wr_up = cand["win_rate"] > base["win_rate"] + 0.3
    dd_down = cand["dd"] < base["dd"] - 0.01
    # three-metric Pareto-ish: at least one up, others not badly worse
    if pnl_up and cand["win_rate"] + 1e-9 >= base["win_rate"] - 1.0 and cand["dd"] <= base["dd"] + 0.02:
        return True
    if wr_up and cand["pnl_pct"] + 1.0 >= base["pnl_pct"] and cand["dd"] <= base["dd"] + 0.02:
        return True
    if dd_down and cand["pnl_pct"] + 0.3 >= base["pnl_pct"] and cand["win_rate"] + 1e-9 >= base["win_rate"] - 0.5:
        return True
    # closed↑ with metrics not worse (thin strategies)
    if cand["closed"] >= base["closed"] + 3 and cand["pnl_pct"] + 0.5 >= base["pnl_pct"] and cand["win_rate"] + 1e-9 >= base["win_rate"] - 1.0 and cand["dd"] <= base["dd"] + 0.02:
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
            # raise size toward higher pnl while keeping dd<=25
            ("mw50", {"max_weight": 0.50}),
            ("mw55", {"max_weight": 0.55}),
            ("mw60", {"max_weight": 0.60}),
            ("mw48", {"max_weight": 0.48}),
            ("mw52", {"max_weight": 0.52}),
            # more fills: slightly looser entry / top2 with cap
            ("gap10_mw50", {"gap_band": [1.0, 5], "max_weight": 0.50}),
            ("gap10_mw55", {"gap_band": [1.0, 5], "max_weight": 0.55}),
            ("vr11_mw50", {"filters": _lim(vr=1.1), "max_weight": 0.50}),
            ("top2_mw30", {"top_n": 2, "max_weight": 0.30}),
            ("top2_mw35", {"top_n": 2, "max_weight": 0.35}),
            ("top2_mw40", {"top_n": 2, "max_weight": 0.40}),
            ("top2_gap12_mw35", {"top_n": 2, "gap_band": [1.2, 5], "max_weight": 0.35}),
            ("top2_gap10_mw35", {"top_n": 2, "gap_band": [1.0, 6], "max_weight": 0.35}),
            ("sent1_mw50", {"sent_min_top": 1, "max_weight": 0.50}),
            ("sent1_top2_mw30", {"sent_min_top": 1, "top_n": 2, "max_weight": 0.30}),
            ("ts4_mw50", {"time_stop": 4, "max_weight": 0.50}),
            ("tp18_35_mw50", {"tp1_atr": 1.8, "tp2_atr": 3.5, "max_weight": 0.50}),
            ("tp26_5_mw50", {"tp1_atr": 2.6, "tp2_atr": 5.0, "max_weight": 0.50}),
            ("s11_mw50", {"stop_atr": 1.1, "max_weight": 0.50}),
            ("s13_mw55", {"stop_atr": 1.3, "max_weight": 0.55}),
            ("ind3_mw55", {"filters": _lim(ind=3), "max_weight": 0.55}),
        ],
        "second": [
            ("cur", {}),
            ("mw50", {"max_weight": 0.50}),
            ("mw55", {"max_weight": 0.55}),
            ("mw60", {"max_weight": 0.60}),
            ("mw52", {"max_weight": 0.52}),
            ("gap10_mw50", {"gap_band": [1.0, 5], "max_weight": 0.50}),
            ("gap10_mw55", {"gap_band": [1.0, 5], "max_weight": 0.55}),
            ("top2_mw30", {"top_n": 2, "max_weight": 0.30}),
            ("top2_mw35", {"top_n": 2, "max_weight": 0.35}),
            ("top2_gap12_mw35", {"top_n": 2, "gap_band": [1.2, 5], "max_weight": 0.35}),
            ("sent1_mw50", {"sent_min_top": 1, "max_weight": 0.50}),
            ("sent1_top2_mw30", {"sent_min_top": 1, "top_n": 2, "max_weight": 0.30}),
            ("ts4_mw50", {"time_stop": 4, "max_weight": 0.50}),
            ("tp26_mw50", {"tp1_atr": 2.6, "tp2_atr": 5.0, "max_weight": 0.50}),
            ("s11_mw50", {"stop_atr": 1.1, "max_weight": 0.50}),
            ("vr11_mw50", {"filters": _lim(vr=1.1), "max_weight": 0.50}),
        ],
        "dayvol": [
            ("cur", {}),
            ("tp26", {"tp1_atr": 2.6}),
            ("tp28", {"tp1_atr": 2.8}),
            ("tp30", {"tp1_atr": 3.0}),
            ("mw60", {"max_weight": 0.60}),
            ("mw70", {"max_weight": 0.70}),
            ("mw80", {"max_weight": 0.80}),
            ("top2_mf08", {"top_n": 2, "filters": _dv(mf=0.8)}),
            ("top2_mf1_vr13", {"top_n": 2, "filters": _dv(mf=1.0, vr=1.3)}),
            ("top2_mf12_chg4", {"top_n": 2, "filters": _dv(mf=1.2, chg=-4)}),
            ("mf04", {"filters": _dv(mf=0.4)}),
            ("mf06", {"filters": _dv(mf=0.6)}),
            ("vr115", {"filters": _dv(vr=1.15)}),
            ("amp28_mf05", {"filters": _dv(amp_lo=2.8, mf=0.5)}),
            ("amt07", {"filters": _dv(amt=0.7)}),
            ("top2_mf06_vr12", {"top_n": 2, "filters": _dv(mf=0.6)}),
            ("stop115", {"stop_atr": 1.15}),
            ("ts3_mw70", {"time_stop": 3, "max_weight": 0.70}),
            ("gapoff_mw70", {"gap_gate": False, "max_weight": 0.70}),
        ],
        "trend": [
            ("cur", {}),
            ("mw28", {"max_weight": 0.28}),
            ("mw30", {"max_weight": 0.30}),
            ("mw22", {"max_weight": 0.22}),
            ("mw27", {"max_weight": 0.27}),
            ("s18_mw25", {"stop_atr": 1.8, "max_weight": 0.25}),
            ("s20_mw25", {"stop_atr": 2.0, "max_weight": 0.25}),
            ("s16_mw25", {"stop_atr": 1.6, "max_weight": 0.25}),
            ("ts7_mw25", {"time_stop": 7, "max_weight": 0.25}),
            ("ts6_mw25", {"time_stop": 6, "max_weight": 0.25}),
            ("tp28_mw25", {"tp1_atr": 2.8, "max_weight": 0.25}),
            ("tp30_mw25", {"tp1_atr": 3.0, "tp2_atr": 5.0, "max_weight": 0.25}),
            ("m5_8_mw25", {"filters": _tr(mom5=8), "max_weight": 0.25}),
            ("m5_10_mw25", {"filters": _tr(mom5=10), "max_weight": 0.25}),
            ("m20_11_mw25", {"filters": _tr(mom20=11), "max_weight": 0.25}),
            ("m20_13_mw25", {"filters": _tr(mom20=13), "max_weight": 0.25}),
            ("vr135_mw25", {"filters": _tr(vr=1.35), "max_weight": 0.25}),
            ("vr14_mw28", {"filters": _tr(vr=1.4), "max_weight": 0.28}),
            ("top3_mw20", {"top_n": 3, "max_weight": 0.20}),
            ("top3_mw22", {"top_n": 3, "max_weight": 0.22}),
            ("top1_mw35", {"top_n": 1, "max_weight": 0.35}),
            ("top1_mw40", {"top_n": 1, "max_weight": 0.40}),
            ("s18_mw28_m5_8", {
                "stop_atr": 1.8, "max_weight": 0.28,
                "filters": _tr(mom5=8),
            }),
            ("mw28_tp30", {"max_weight": 0.28, "tp1_atr": 3.0, "tp2_atr": 5.5}),
        ],
    }

    out: dict = {"start_last": start_last, "strategies": {}}
    for sid, variants in cands.items():
        base_spec = copy.deepcopy(STRATEGY_MAP[sid])
        base = paper_run(mkt, profile, sid, copy.deepcopy(base_spec), start_last)
        min_closed = 4 if sid != "trend" else 15
        print(
            f"=== {sid} base wr={base['win_rate']:.1f} pnl={base['pnl_pct']:+.2f}% "
            f"dd={base['dd']*100:.1f}% n={base['closed']} grad={base['grad']} ===",
            flush=True,
        )
        rows = []
        best = None
        for name, patch in variants:
            spec = copy.deepcopy(base_spec)
            spec.update(patch)
            p = paper_run(mkt, profile, sid, spec, start_last)
            lift = is_lift(base, p, min_closed=min_closed)
            rows.append({"name": name, "patch": patch, "paper": p, "ok": lift})
            tag = " OK" if lift else ""
            print(
                f"  {name:22} wr={p['win_rate']:5.1f} pnl={p['pnl_pct']:+7.2f}% "
                f"dd={p['dd']*100:5.1f}% n={p['closed']:2d}{tag}",
                flush=True,
            )
            if lift and (best is None or rank_key(p) > rank_key(best["paper"])):
                best = rows[-1]
        if best is None:
            pool = [r for r in rows if r["paper"]["closed"] >= min_closed and rank_key(r["paper"]) > rank_key(base)]
            if pool:
                best = max(pool, key=lambda r: rank_key(r["paper"]))
        out["strategies"][sid] = {
            "base": base,
            "best": None if not best else {"name": best["name"], "patch": best["patch"], "paper": best["paper"]},
            "rows": rows,
        }
        if best:
            bp = best["paper"]
            print(
                f"  BEST {best['name']}: wr {base['win_rate']:.1f}->{bp['win_rate']:.1f} "
                f"pnl {base['pnl_pct']:+.2f}->{bp['pnl_pct']:+.2f} "
                f"dd {base['dd']*100:.1f}->{bp['dd']*100:.1f} n {base['closed']}->{bp['closed']}",
                flush=True,
            )
        else:
            print("  BEST none", flush=True)

    out["elapsed_sec"] = round(time.monotonic() - t0, 1)
    path = ROOT / "data" / "paper_boost4.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"DONE {out['elapsed_sec']}s -> {path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
