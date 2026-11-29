"""Reset lab accounts from STRATEGY_MAP, paper catch-up ~45d (select→buy→sell)."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in ("packages/core", "packages/data", "packages/engine", "packages/api"):
    sys.path.insert(0, str(ROOT / p))

STRATEGIES = ("daban", "second", "trend", "dayvol")


def main() -> int:
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine import harness, paper
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_api.lab_store import get_lab
    from alphaforge_api.deps import store

    t0 = time.monotonic()
    paper.MAX_CATCHUP = 50
    reset_market()
    mkt = get_market()
    profile = store().profile()
    lab = get_lab()
    dates = list(mkt.dates)
    start_last = dates[max(0, len(dates) - 46)].isoformat()
    print(f"catch-up from {start_last} -> {mkt.trade_date}", flush=True)

    summary: dict = {"strategies": {}}
    for sid in STRATEGIES:
        spec = dict(STRATEGY_MAP[sid])
        acc = paper.empty_account(sid, spec.get("name") or sid, spec)
        acc["last_run"] = start_last
        lab.put_account(acc)
        print(f"=== {sid} stepping ===", flush=True)
        acc, info = paper.step(mkt, acc, profile)
        lab.put_account(acc)
        snap = paper.snapshot(mkt, acc)
        sum_ = snap.get("summary") or {}
        stats = snap.get("statistics") or {}
        gv = harness.graduate_verdict(snap)
        trades = acc.get("trades") or []
        buys = sum(1 for t in trades if t.get("side") == "BUY")
        sells = sum(1 for t in trades if t.get("side") == "SELL")
        exec_rows = acc.get("execution") or []
        fill_n = sum(int(e.get("filled_count") or 0) for e in exec_rows if isinstance(e, dict))
        order_n = sum(int(e.get("order_count") or e.get("orders") or 0)
                      for e in exec_rows if isinstance(e, dict))
        row = {
            "paper": {
                "nav": sum_.get("nav"),
                "pnl_pct": sum_.get("pnl_pct"),
                "position_ratio": sum_.get("position_ratio"),
                "positions": len(acc.get("positions") or []),
                "orders": len(acc.get("orders") or []),
                "closed": stats.get("closed_count") or len([
                    t for t in trades if t.get("side") == "SELL"
                ]),
                "win_rate": stats.get("win_rate"),
                "buys": buys,
                "sells": sells,
                "equity_n": len(acc.get("equity") or []),
                "last_run": acc.get("last_run"),
                "exec_orders": order_n,
                "exec_fills": fill_n,
                "dates": (info or {}).get("dates"),
            },
            "graduation": {
                "ready": gv.get("ready"),
                "action": gv.get("action"),
                "reason": gv.get("reason"),
                "checks": [
                    {"key": c.get("key"), "pass": c.get("pass"),
                     "label": c.get("label"), "value": c.get("value")}
                    for c in (gv.get("checks") or [])
                ],
            },
            "params": {
                "time_stop": (acc.get("params") or {}).get("time_stop"),
                "stop_atr": (acc.get("params") or {}).get("stop_atr"),
                "gap_band": (acc.get("params") or {}).get("gap_band"),
                "sent_min_top": (acc.get("spec") or {}).get("sent_min_top"),
            },
        }
        summary["strategies"][sid] = row
        print(
            f"{sid:8} nav={row['paper']['nav']} pnl={row['paper']['pnl_pct']}% "
            f"wr={row['paper']['win_rate']} closed={row['paper']['closed']} "
            f"buys={buys} sells={sells} pos={row['paper']['positions']} "
            f"grad={row['graduation']['action']} — {row['graduation']['reason']}",
            flush=True,
        )

    summary["elapsed_sec"] = round(time.monotonic() - t0, 1)
    out = ROOT / "data" / "round13_paper.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"DONE {summary['elapsed_sec']}s -> {out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
