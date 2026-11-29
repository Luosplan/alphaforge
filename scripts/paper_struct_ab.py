"""Paper-first structure A/B for daban/second (select→buy→sell).

Cold-market reality: sent=6 → zero fills. Backtest-chasing long holds
bleed losers for 10–11 days. Search only tradable short structures.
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
    acc, info = paper.step(mkt, acc, profile)
    snap = paper.snapshot(mkt, acc)
    sum_ = snap.get("summary") or {}
    stats = snap.get("statistics") or {}
    gv = harness.graduate_verdict(snap)
    reasons: dict[str, int] = {}
    for t in acc.get("trades") or []:
        if (t.get("side") or "").lower() not in ("sell", "s", "trim"):
            continue
        r = str(t.get("reason") or t.get("note") or "?")
        reasons[r] = reasons.get(r, 0) + 1
    return {
        "nav": sum_.get("nav"),
        "pnl_pct": float(sum_.get("pnl_pct") or 0),
        "closed": int(stats.get("closed_count") or 0),
        "win_rate": float(stats.get("win_rate") or 0),
        "positions": len(acc.get("positions") or []),
        "equity_n": len(acc.get("equity") or []),
        "grad": gv.get("action"),
        "grad_reason": gv.get("reason"),
        "exits": reasons,
        "dates_n": len((info or {}).get("dates") or []),
    }


def bt_run(mkt, profile, spec: dict, days: int) -> dict:
    from alphaforge_engine import backtest as bt
    m = bt.run_backtest(
        mkt, spec, days=days, max_codes=600, capital=1_000_000.0, profile=profile,
    )["metrics"]
    return {
        "ret": float(m["total_return"]),
        "wr": float(m["win_rate"]),
        "dd": float(m["max_drawdown"]),
        "n": m.get("closed_count"),
    }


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

    # patches: short-term oriented
    variants = [
        ("cur", {}),
        ("s3", {"sent_min_top": 3}),
        ("s2", {"sent_min_top": 2}),
        ("s2_ts5", {"sent_min_top": 2, "time_stop": 5}),
        ("s2_ts4", {"sent_min_top": 2, "time_stop": 4}),
        ("s2_ts3", {"sent_min_top": 2, "time_stop": 3}),
        ("s3_ts5", {"sent_min_top": 3, "time_stop": 5}),
        ("s3_ts4", {"sent_min_top": 3, "time_stop": 4}),
        ("s2_ts5_stop18", {"sent_min_top": 2, "time_stop": 5, "stop_atr": 1.8}),
        ("s2_ts4_stop18", {"sent_min_top": 2, "time_stop": 4, "stop_atr": 1.8}),
        ("s2_ts5_gap07", {"sent_min_top": 2, "time_stop": 5, "gap_band": [0.7, 7]}),
        ("s2_ts5_tp45", {"sent_min_top": 2, "time_stop": 5, "tp2_atr": 4.5}),
        ("s2_ts5_top2", {"sent_min_top": 2, "time_stop": 5, "top_n": 2}),
        ("s3_ts5_stop18", {"sent_min_top": 3, "time_stop": 5, "stop_atr": 1.8}),
        ("s2_ts7", {"sent_min_top": 2, "time_stop": 7}),
        ("s3_ts7", {"sent_min_top": 3, "time_stop": 7}),
    ]

    out: dict = {"start_last": start_last, "strategies": {}}
    for sid in ("daban", "second"):
        base = copy.deepcopy(STRATEGY_MAP[sid])
        rows = []
        print(f"=== {sid} ===", flush=True)
        for name, patch in variants:
            spec = copy.deepcopy(base)
            spec.update(patch)
            p = paper_run(mkt, profile, sid, spec, start_last)
            # only backtest candidates that actually trade on paper
            b750 = bt_run(mkt, profile, spec, 750) if p["closed"] > 0 or name == "cur" else None
            b250 = bt_run(mkt, profile, spec, 250) if p["closed"] > 0 or name == "cur" else None
            row = {"name": name, "patch": patch, "paper": p, "bt750": b750, "bt250": b250}
            rows.append(row)
            print(
                f"  {name:16} paper closed={p['closed']:2d} pnl={p['pnl_pct']:+6.2f}% "
                f"wr={p['win_rate']:5.1f} nav={p['nav']} exits={p['exits']}",
                flush=True,
            )
        tradable = [r for r in rows if r["paper"]["closed"] >= 3]
        if tradable:
            best = max(
                tradable,
                key=lambda r: (
                    r["paper"]["pnl_pct"],
                    r["paper"]["win_rate"],
                    r["paper"]["closed"],
                ),
            )
        else:
            # fall back: any with closed>0
            cand = [r for r in rows if r["paper"]["closed"] > 0]
            best = max(cand, key=lambda r: r["paper"]["pnl_pct"]) if cand else None
        out["strategies"][sid] = {
            "rows": rows,
            "best": None if not best else {
                "name": best["name"], "patch": best["patch"],
                "paper": best["paper"], "bt750": best["bt750"], "bt250": best["bt250"],
            },
        }
        if best:
            print(
                f"  BEST {best['name']} paper pnl={best['paper']['pnl_pct']:+.2f}% "
                f"wr={best['paper']['win_rate']} closed={best['paper']['closed']}",
                flush=True,
            )

    # refresh dayvol/trend current paper readout
    for sid in ("dayvol", "trend"):
        p = paper_run(mkt, profile, sid, copy.deepcopy(STRATEGY_MAP[sid]), start_last)
        out["strategies"][sid] = {"paper": p}
        print(
            f"=== {sid} pnl={p['pnl_pct']:+.2f}% closed={p['closed']} "
            f"wr={p['win_rate']} grad={p['grad']}",
            flush=True,
        )

    out["elapsed_sec"] = round(time.monotonic() - t0, 1)
    path = ROOT / "data" / "paper_struct_ab.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"DONE {out['elapsed_sec']}s -> {path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
