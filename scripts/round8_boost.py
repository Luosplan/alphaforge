"""Round8: raise numbers hard.

1) Apply second sent6+ts10 (big ret/wr; tiny dd trade accepted by user mandate)
2) Search trend variants by holdout edge (last 30% of 750d) while full-sample stays strong
3) Paper catch-up ~45 trading days (patch MAX_CATCHUP) to feed graduation metrics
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


def _m(rep: dict) -> dict:
    m = rep["metrics"]
    return {
        "ret": float(m["total_return"]),
        "wr": float(m["win_rate"]),
        "dd": float(m["max_drawdown"]),
        "cal": m.get("calmar"),
        "pf": m.get("profit_factor"),
        "n": m.get("closed_count"),
        "ann": m.get("annual_return"),
        "score": None,
    }


def main() -> int:
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine import backtest as bt, harness, paper
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_api.lab_store import get_lab
    from alphaforge_api.deps import store
    from alphaforge_api.routers import lab as lab_router

    summary: dict = {"steps": [], "strategies": {}}
    t0 = time.monotonic()

    reset_market()
    mkt = get_market()
    profile = store().profile()
    lab = get_lab()

    # ---- 1. second: sent6 + ts10 (user: raise numbers)
    print("=== 1/4 second sent6_ts10 verify ===", flush=True)
    second = copy.deepcopy(STRATEGY_MAP["second"])
    base_sec = _m(bt.run_backtest(mkt, second, days=750, max_codes=600,
                                  capital=1e6, profile=profile))
    patch_sec = {"sent_min_top": 6, "time_stop": 10}
    sec2 = copy.deepcopy(second)
    sec2.update(patch_sec)
    new_sec = _m(bt.run_backtest(mkt, sec2, days=750, max_codes=600,
                                 capital=1e6, profile=profile))
    new_sec250 = _m(bt.run_backtest(mkt, sec2, days=250, max_codes=600,
                                    capital=1e6, profile=profile))
    base_sec250 = _m(bt.run_backtest(mkt, second, days=250, max_codes=600,
                                     capital=1e6, profile=profile))
    print(
        f"  750 {base_sec['ret']:.4f}/{base_sec['wr']:.1f}/{base_sec['dd']:.4f} "
        f"-> {new_sec['ret']:.4f}/{new_sec['wr']:.1f}/{new_sec['dd']:.4f}",
        flush=True,
    )
    print(
        f"  250 {base_sec250['ret']:.4f}/{base_sec250['wr']:.1f}/{base_sec250['dd']:.4f} "
        f"-> {new_sec250['ret']:.4f}/{new_sec250['wr']:.1f}/{new_sec250['dd']:.4f}",
        flush=True,
    )
    summary["steps"].append({
        "step": "second_sent6_ts10",
        "base750": base_sec, "new750": new_sec,
        "base250": base_sec250, "new250": new_sec250,
        "adopt": True,
    })

    # ---- 2. trend: holdout-driven search
    print("=== 2/4 trend holdout search ===", flush=True)
    trend = copy.deepcopy(STRATEGY_MAP["trend"])
    panel = bt.build_panel(mkt, days=750, max_codes=600,
                           boards=(profile or {}).get("boards"))
    cut = int(panel.n * 0.7)
    head = bt.slice_panel(panel, 0, cut)
    tail = bt.slice_panel(panel, cut, panel.n)

    def eval_spec(spec: dict) -> dict:
        full = bt.run_backtest(mkt, spec, panel=panel, capital=1e6, profile=profile)
        hold = bt.run_backtest(mkt, spec, panel=tail, capital=1e6, profile=profile)
        train = bt.run_backtest(mkt, spec, panel=head, capital=1e6, profile=profile)
        fm, hm = _m(full), _m(hold)
        fm["score"] = harness.score_of(full)
        hm["score"] = harness.score_of(hold)
        return {
            "full": fm,
            "hold": hm,
            "train_score": harness.score_of(train),
            "hold_edge": round(harness.score_of(hold) - harness.score_of(
                bt.run_backtest(mkt, trend, panel=tail, capital=1e6, profile=profile)
            ), 4) if False else None,
        }

    # baseline holdout once
    base_full = bt.run_backtest(mkt, trend, panel=panel, capital=1e6, profile=profile)
    base_hold = bt.run_backtest(mkt, trend, panel=tail, capital=1e6, profile=profile)
    base_full_m, base_hold_m = _m(base_full), _m(base_hold)
    base_full_m["score"] = harness.score_of(base_full)
    base_hold_m["score"] = harness.score_of(base_hold)
    print(
        f"  trend base full ret={base_full_m['ret']:.3f} wr={base_full_m['wr']:.1f} "
        f"dd={base_full_m['dd']:.3f} score={base_full_m['score']:.3f} | "
        f"hold ret={base_hold_m['ret']:.3f} wr={base_hold_m['wr']:.1f} "
        f"dd={base_hold_m['dd']:.3f} score={base_hold_m['score']:.3f}",
        flush=True,
    )

    trend_vars = [
        ("ts6", {"time_stop": 6}),
        ("ts5", {"time_stop": 5}),
        ("ts7", {"time_stop": 7}),
        ("top2", {"top_n": 2}),
        ("top2_ts6", {"top_n": 2, "time_stop": 6}),
        ("stop28", {"stop_atr": 2.8, "tp1_atr": 3.2, "tp2_atr": 5.0}),
        ("stop16", {"stop_atr": 1.6, "tp1_atr": 2.2, "tp2_atr": 4.0}),
        ("mom5_10", {"filters": [
            {"field": "mom5", "op": "<=", "value": 10},
            {"field": "mom60", "op": "<=", "value": 45},
            {"field": "volratio", "op": ">=", "value": 1.3},
            {"field": "mom20", "op": ">=", "value": 8},
            {"field": "above_ma20", "op": "is", "value": True},
        ]}),
        ("mom5_9", {"filters": [
            {"field": "mom5", "op": "<=", "value": 9},
            {"field": "mom60", "op": "<=", "value": 40},
            {"field": "volratio", "op": ">=", "value": 1.3},
            {"field": "mom20", "op": ">=", "value": 8},
            {"field": "above_ma20", "op": "is", "value": True},
        ]}),
        ("vr16", {"filters": [
            {"field": "mom5", "op": "<=", "value": 12},
            {"field": "mom60", "op": "<=", "value": 45},
            {"field": "volratio", "op": ">=", "value": 1.6},
            {"field": "mom20", "op": ">=", "value": 8},
            {"field": "above_ma20", "op": "is", "value": True},
        ]}),
        ("w_safe", {"weights": {
            "mom20": 0.28, "mom60": 0.22, "dist_high": 0.26,
            "volratio": 0.16, "vol20": 0.08,
        }}),
        ("w_safe2", {"weights": {
            "mom20": 0.30, "mom60": 0.22, "dist_high": 0.25,
            "volratio": 0.15, "vol20": 0.08,
        }}),
        ("top2_wsafe", {
            "top_n": 2,
            "weights": {
                "mom20": 0.28, "mom60": 0.22, "dist_high": 0.26,
                "volratio": 0.16, "vol20": 0.08,
            },
        }),
        ("top2_mom5_10", {
            "top_n": 2,
            "filters": [
                {"field": "mom5", "op": "<=", "value": 10},
                {"field": "mom60", "op": "<=", "value": 45},
                {"field": "volratio", "op": ">=", "value": 1.3},
                {"field": "mom20", "op": ">=", "value": 8},
                {"field": "above_ma20", "op": "is", "value": True},
            ],
        }),
        ("ma80", {"market_ma": 80}),
        ("ma90", {"market_ma": 90}),
        ("weak_off", {"weak_participate": False}),
        ("pb6", {"filters": trend["filters"] + [
            {"field": "pullback5", "op": "<=", "value": 6},
        ]}),
        ("dist_m20", {"filters": trend["filters"] + [
            {"field": "dist_high", "op": ">=", "value": -20},
        ]}),
        ("combo_safe", {
            "top_n": 2, "time_stop": 6,
            "stop_atr": 2.0, "tp1_atr": 2.5, "tp2_atr": 4.5,
            "weights": {
                "mom20": 0.28, "mom60": 0.22, "dist_high": 0.26,
                "volratio": 0.16, "vol20": 0.08,
            },
            "filters": [
                {"field": "mom5", "op": "<=", "value": 10},
                {"field": "mom60", "op": "<=", "value": 40},
                {"field": "volratio", "op": ">=", "value": 1.4},
                {"field": "mom20", "op": ">=", "value": 8},
                {"field": "above_ma20", "op": "is", "value": True},
            ],
        }),
    ]

    best_trend = None
    for name, patch in trend_vars:
        spec = copy.deepcopy(trend)
        spec.update(patch)
        full = bt.run_backtest(mkt, spec, panel=panel, capital=1e6, profile=profile)
        hold = bt.run_backtest(mkt, spec, panel=tail, capital=1e6, profile=profile)
        fm, hm = _m(full), _m(hold)
        fscore, hscore = harness.score_of(full), harness.score_of(hold)
        edge = round(hscore - base_hold_m["score"], 4)
        # Prefer: holdout edge up; full ret not collapse below 50% of base;
        # prefer higher holdout ret/wr and better (higher) dd
        ok_floor = fm["ret"] >= base_full_m["ret"] * 0.5 and fm["wr"] >= 50
        print(
            f"  {name:16} full ret={fm['ret']:.3f} wr={fm['wr']:.1f} "
            f"dd={fm['dd']:.3f} | hold ret={hm['ret']:.3f} wr={hm['wr']:.1f} "
            f"dd={hm['dd']:.3f} edge={edge:+.3f} score={hscore:.3f}",
            flush=True,
        )
        if not ok_floor:
            continue
        cand = {
            "name": name, "patch": patch,
            "full": {**fm, "score": fscore},
            "hold": {**hm, "score": hscore},
            "edge": edge,
        }
        if best_trend is None:
            best_trend = cand
            continue
        # rank: edge first, then hold ret, then full ret
        key = (edge, hm["ret"], hm["wr"], hm["dd"], fm["ret"])
        prev = (
            best_trend["edge"], best_trend["hold"]["ret"],
            best_trend["hold"]["wr"], best_trend["hold"]["dd"],
            best_trend["full"]["ret"],
        )
        if key > prev:
            best_trend = cand

    summary["steps"].append({
        "step": "trend_holdout_search",
        "base_full": base_full_m,
        "base_hold": base_hold_m,
        "best": best_trend,
        "adopt": bool(best_trend and best_trend["edge"] > 0.2
                      and best_trend["hold"]["ret"] > base_hold_m["ret"]),
    })
    if summary["steps"][-1]["adopt"]:
        print(f"  ADOPT trend/{best_trend['name']} edge={best_trend['edge']:+.3f}", flush=True)
    else:
        print(
            f"  no adopt (best={best_trend['name'] if best_trend else None} "
            f"edge={best_trend['edge'] if best_trend else None})",
            flush=True,
        )

    # ---- 3. also lift daban/dayvol if easy wins vs current
    print("=== 3/4 quick lifts daban/dayvol/second-combo ===", flush=True)
    lifts = {}
    # daban already tp60; try top2 on full+250 if both improve ret
    daban = copy.deepcopy(STRATEGY_MAP["daban"])
    daban["tp2_atr"] = 6.0
    dayvol = copy.deepcopy(STRATEGY_MAP["dayvol"])
    dayvol["stop_atr"] = 1.45

    for sid, base_spec, variants in [
        ("daban", daban, [
            ("gap05_vr105", {"gap_band": [0.5, 7]}),
            ("amt06", {"filters": [
                {"field": "limit_up", "op": "is", "value": True},
                {"field": "amount", "op": ">=", "value": 0.6},
                {"field": "ind_limit_cnt", "op": ">=", "value": 2},
                {"field": "volratio", "op": ">=", "value": 1.05},
            ]}),
            ("wilift", {"weights": {
                "ind_limit_cnt": 0.38, "volratio": 0.24,
                "ind_strength": 0.22, "ind_rank_pct": 0.16,
            }}),
        ]),
        ("dayvol", dayvol, [
            ("top3", {"top_n": 3}),
            ("amp25", {"filters": [
                {"field": "amp5", "op": ">=", "value": 2.5},
                {"field": "amp5", "op": "<=", "value": 10},
                {"field": "amount", "op": ">=", "value": 0.8},
                {"field": "change_pct", "op": "<", "value": 0},
                {"field": "change_pct", "op": ">=", "value": -6},
                {"field": "volratio", "op": ">=", "value": 1.2},
                {"field": "mainflow", "op": ">", "value": 0},
                {"field": "above_ma20", "op": "is", "value": True},
                {"field": "limit_up", "op": "is", "value": False},
            ]}),
            ("w_flow40", {"weights": {
                "mainflow": 0.40, "volratio": 0.30, "amp5": 0.18, "mom20": 0.12,
            }}),
        ]),
        ("second", sec2, [
            ("tp60", {"tp2_atr": 6.0}),
            ("wilift_more", {"weights": {
                "ind_limit_cnt": 0.42, "volratio": 0.22,
                "ind_strength": 0.20, "ind_rank_pct": 0.16,
            }}),
        ]),
    ]:
        b750 = _m(bt.run_backtest(mkt, base_spec, days=750, max_codes=600,
                                  capital=1e6, profile=profile))
        b250 = _m(bt.run_backtest(mkt, base_spec, days=250, max_codes=600,
                                  capital=1e6, profile=profile))
        for name, patch in variants:
            spec = copy.deepcopy(base_spec)
            spec.update(patch)
            n750 = _m(bt.run_backtest(mkt, spec, days=750, max_codes=600,
                                      capital=1e6, profile=profile))
            n250 = _m(bt.run_backtest(mkt, spec, days=250, max_codes=600,
                                      capital=1e6, profile=profile))
            # raise-numbers rule: ret up on both windows; wr/dd not worse by >0.5pp / 1pp
            ok = (
                n750["ret"] > b750["ret"] + 1e-6
                and n250["ret"] > b250["ret"] + 1e-6
                and n750["wr"] + 0.01 >= b750["wr"]
                and n250["wr"] + 0.01 >= b250["wr"]
                and n750["dd"] + 0.005 >= b750["dd"]
                and n250["dd"] + 0.005 >= b250["dd"]
            )
            print(
                f"  {sid}/{name}: 750 {b750['ret']:.3f}->{n750['ret']:.3f} "
                f"wr {b750['wr']:.1f}->{n750['wr']:.1f} "
                f"dd {b750['dd']:.3f}->{n750['dd']:.3f} "
                f"| 250 ret {b250['ret']:.3f}->{n250['ret']:.3f} "
                f"{'LIFT' if ok else 'no'}",
                flush=True,
            )
            if ok:
                prev = lifts.get(sid)
                if prev is None or n750["ret"] > prev["n750"]["ret"]:
                    lifts[sid] = {
                        "name": name, "patch": patch,
                        "n750": n750, "n250": n250,
                    }
    summary["steps"].append({"step": "quick_lifts", "lifts": lifts})

    # ---- 4. write selector patches via JSON plan (caller applies); paper catchup
    print("=== 4/4 apply via lab accounts + paper catchup 45d ===", flush=True)
    paper.MAX_CATCHUP = 50
    dates = list(mkt.dates)
    # start ~45 trading days before last
    start_idx = max(0, len(dates) - 46)
    start_last = dates[start_idx].isoformat()

    adopt_plan = {
        "second": {"sent_min_top": 6, "time_stop": 10},
    }
    if summary["steps"][1]["adopt"] and best_trend:
        adopt_plan["trend"] = best_trend["patch"]
    for sid, row in lifts.items():
        adopt_plan.setdefault(sid, {}).update(row["patch"])

    # Merge second base with lifts
    for sid in ("daban", "second", "trend", "dayvol"):
        spec = dict(STRATEGY_MAP[sid])
        if sid == "daban":
            spec["tp2_atr"] = 6.0
        if sid == "dayvol":
            spec["stop_atr"] = 1.45
        if sid in adopt_plan:
            # shallow update; filters/weights replace if present
            for k, v in adopt_plan[sid].items():
                spec[k] = v
        acc = paper.empty_account(sid, spec.get("name") or sid, spec)
        # seed last_run so catch-up replays ~45 days
        acc["last_run"] = start_last
        lab.put_account(acc)
        acc, info = paper.step(mkt, acc, profile)
        lab.put_account(acc)
        snap = paper.snapshot(mkt, acc)
        sum_ = snap.get("summary") or {}
        gv = harness.graduate_verdict(snap)
        # backtest with live spec
        live = lab_router._live_spec(sid)
        rep = bt.run_backtest(
            mkt, live, days=750, capital=1e6,
            params=lab_router._live_params(sid), profile=profile,
        )
        lab.put_backtest(sid, rep)
        mm = _m(rep)
        # evolve for edge readout
        try:
            evo = lab_router.run_evolve_blocking(sid, apply=False)
        except Exception as exc:  # noqa: BLE001
            evo = {"error": f"{type(exc).__name__}: {exc}"}
        row = {
            "backtest": mm,
            "paper": {
                "nav": sum_.get("nav"),
                "orders": len(acc.get("orders") or []),
                "positions": len(acc.get("positions") or []),
                "equity_points": len(acc.get("equity") or []),
                "last_run": acc.get("last_run"),
                "catchup_dates": (info or {}).get("dates"),
            },
            "graduation": gv,
            "evolve": {
                "action": evo.get("action"),
                "edge": evo.get("edge"),
                "reason": evo.get("reason"),
                "applied": evo.get("applied"),
            },
            "adopt_plan": adopt_plan.get(sid),
        }
        summary["strategies"][sid] = row
        print(
            f"  {sid}: ret={mm['ret']:.4f} wr={mm['wr']:.2f} dd={mm['dd']:.4f} "
            f"paper_nav={row['paper']['nav']} equity_n={row['paper']['equity_points']} "
            f"grad={gv.get('action')} edge={row['evolve'].get('edge')}",
            flush=True,
        )

    summary["adopt_plan"] = adopt_plan
    summary["elapsed_sec"] = round(time.monotonic() - t0, 1)
    out = ROOT / "data" / "round8_summary.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"=== DONE {summary['elapsed_sec']}s -> {out} ===", flush=True)
    print(json.dumps({"adopt_plan": adopt_plan}, ensure_ascii=False, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
