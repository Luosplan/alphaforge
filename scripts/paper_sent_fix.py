"""Compare sent_min_top for daban/second via REAL paper catch-up (select→buy→sell).

Decision rule (live-path first):
  1) paper must produce closed trades (idle account cannot graduate)
  2) among tradable gates, prefer better paper pnl / win_rate / fill
  3) report 750/250 backtest as secondary — not the adoption driver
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


def _bt(mkt, profile, spec, days: int) -> dict:
    from alphaforge_engine import backtest as bt
    m = bt.run_backtest(
        mkt, spec, days=days, max_codes=600, capital=1_000_000.0, profile=profile,
    )["metrics"]
    return {
        "ret": float(m["total_return"]),
        "wr": float(m["win_rate"]),
        "dd": float(m["max_drawdown"]),
        "n": m.get("closed_count"),
        "cal": m.get("calmar"),
    }


def _paper(mkt, profile, sid: str, spec: dict, start_last: str) -> dict:
    from alphaforge_engine import paper, harness
    paper.MAX_CATCHUP = 50
    acc = paper.empty_account(sid, spec.get("name") or sid, spec)
    acc["last_run"] = start_last
    acc, info = paper.step(mkt, acc, profile)
    snap = paper.snapshot(mkt, acc)
    sum_ = snap.get("summary") or {}
    stats = snap.get("statistics") or {}
    gv = harness.graduate_verdict(snap)
    exec_rows = acc.get("execution") or []
    orders = 0
    filled = 0
    for er in exec_rows:
        # prefer structured counters if present
        if er.get("order_count") is not None:
            orders += int(er.get("order_count") or 0)
            filled += int(er.get("filled_count") or 0)
            continue
        for sk in er.get("skips") or []:
            orders += 1
        # trades logged same day roughly
    trades = acc.get("trades") or []
    buys = sum(1 for t in trades if (t.get("side") or t.get("action") or "").upper() in ("BUY", "买", "买入")
               or t.get("side") == "buy")
    # fallback: count BUY from log / trades shape
    if not buys:
        buys = sum(1 for t in trades if float(t.get("shares") or 0) > 0 and (
            t.get("side") in ("buy", "BUY") or "买" in str(t.get("reason") or t.get("note") or "")
        ))
    return {
        "nav": sum_.get("nav"),
        "pnl_pct": sum_.get("pnl_pct"),
        "closed": int(stats.get("closed_count") or 0),
        "win_rate": stats.get("win_rate"),
        "positions": len(acc.get("positions") or []),
        "pending_orders": len(acc.get("orders") or []),
        "equity_n": len(acc.get("equity") or []),
        "trade_rows": len(trades),
        "last_run": acc.get("last_run"),
        "grad_action": gv.get("action"),
        "grad_reason": gv.get("reason"),
        "grad_checks": [
            {"label": c.get("label"), "pass": c.get("pass"), "value": c.get("value")}
            for c in (gv.get("checks") or [])
        ],
        "dates_n": len((info or {}).get("dates") or []),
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

    gates = (6, 5, 4, 3, 2, 1, 0)
    out: dict = {"start_last": start_last, "strategies": {}}

    for sid in ("daban", "second"):
        base = copy.deepcopy(STRATEGY_MAP[sid])
        rows = []
        print(f"=== {sid} ===", flush=True)
        for sent in gates:
            spec = copy.deepcopy(base)
            spec["sent_min_top"] = sent
            if sent == 0:
                spec["sent_min_top"] = 0
            p = _paper(mkt, profile, sid, spec, start_last)
            b750 = _bt(mkt, profile, spec, 750)
            b250 = _bt(mkt, profile, spec, 250)
            row = {"sent": sent, "paper": p, "bt750": b750, "bt250": b250}
            rows.append(row)
            print(
                f"  sent={sent} paper closed={p['closed']} pnl={p['pnl_pct']} "
                f"wr={p['win_rate']} nav={p['nav']} | "
                f"750 ret={b750['ret']:.3f} wr={b750['wr']:.1f} n={b750['n']} | "
                f"250 ret={b250['ret']:.3f} wr={b250['wr']:.1f}",
                flush=True,
            )
        # pick: must have paper closed>0; then max paper pnl_pct; tie → higher wr
        tradable = [r for r in rows if r["paper"]["closed"] > 0]
        if tradable:
            best = max(
                tradable,
                key=lambda r: (
                    float(r["paper"].get("pnl_pct") or -999),
                    float(r["paper"].get("win_rate") or 0),
                    -int(r["sent"]),
                ),
            )
        else:
            best = None
        out["strategies"][sid] = {"rows": rows, "best_sent": None if not best else best["sent"],
                                  "best": best}

    # also baseline paper for dayvol/trend with CURRENT map (sanity)
    for sid in ("dayvol", "trend"):
        spec = copy.deepcopy(STRATEGY_MAP[sid])
        p = _paper(mkt, profile, sid, spec, start_last)
        out["strategies"][sid] = {"paper": p}
        print(
            f"=== {sid} current paper closed={p['closed']} pnl={p['pnl_pct']} "
            f"wr={p['win_rate']} grad={p['grad_action']}",
            flush=True,
        )

    out["elapsed_sec"] = round(time.monotonic() - t0, 1)
    path = ROOT / "data" / "paper_sent_fix.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"DONE {out['elapsed_sec']}s -> {path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
