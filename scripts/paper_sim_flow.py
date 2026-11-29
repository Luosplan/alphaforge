"""真实模拟闭环：按 STRATEGY_MAP 重置账户 → 选股/撮合买卖追平 → 毕业门槛。

不算回测拧参。只跑 paper.step 的选股→次日开盘买→止损/止盈/时间止损卖。
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in ("packages/core", "packages/data", "packages/engine", "packages/api"):
    sys.path.insert(0, str(ROOT / p))

STRATEGIES = ("daban", "second", "trend", "dayvol")
CATCHUP_DAYS = 220  # 盖住 2026-03/04 情绪高峰，否则打板/一进二近窗冰点零成交


def _exec_stats(acc: dict) -> dict:
    rows = acc.get("execution") or []
    orders = fills = 0
    bps: list[float] = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        orders += int(r.get("order_count") or r.get("orders") or 0)
        fills += int(r.get("filled_count") or r.get("filled") or 0)
        if r.get("avg_adverse_bps") is not None:
            bps.append(float(r["avg_adverse_bps"]))
        for item in r.get("orders") or []:
            if isinstance(item, dict) and item.get("adverse_bps") is not None:
                bps.append(float(item["adverse_bps"]))
    return {
        "orders": orders,
        "fill_rate": round(fills / orders * 100, 1) if orders else None,
        "avg_adverse_bps": round(sum(bps) / len(bps), 1) if bps else None,
    }


def main() -> int:
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine import harness, paper
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_api.lab_store import get_lab
    from alphaforge_api.deps import store

    t0 = time.monotonic()
    paper.MAX_CATCHUP = CATCHUP_DAYS
    reset_market()
    mkt = get_market()
    profile = store().profile()
    lab = get_lab()
    dates = list(mkt.dates)
    start_last = dates[max(0, len(dates) - CATCHUP_DAYS - 1)].isoformat()
    print(
        f"catchup from {start_last} -> {dates[-1].isoformat()} "
        f"({CATCHUP_DAYS}d) MAX_CATCHUP={paper.MAX_CATCHUP}",
        flush=True,
    )

    summary: dict = {"start_last": start_last, "strategies": {}}
    for sid in STRATEGIES:
        spec = dict(STRATEGY_MAP[sid])
        print(f"=== {sid} reset + paper.step ===", flush=True)
        acc = paper.empty_account(sid, spec.get("name") or sid, spec)
        acc["last_run"] = start_last
        lab.put_account(acc)
        t1 = time.monotonic()
        acc, info = paper.step(mkt, acc, profile)
        lab.put_account(acc)
        snap = paper.snapshot(mkt, acc)
        sum_ = snap.get("summary") or {}
        stats = snap.get("statistics") or {}
        exec_h = _exec_stats(acc)
        gv = harness.graduate_verdict(snap, execution=exec_h)
        buys = [t for t in (acc.get("trades") or []) if t.get("side") == "BUY"]
        sells = [t for t in (acc.get("trades") or []) if t.get("side") == "SELL"]
        row = {
            "elapsed_sec": round(time.monotonic() - t1, 1),
            "dates": (info or {}).get("dates"),
            "steps": len((info or {}).get("steps") or []),
            "nav": sum_.get("nav"),
            "pnl_pct": sum_.get("pnl_pct"),
            "position_ratio": sum_.get("position_ratio"),
            "positions": len(acc.get("positions") or []),
            "open_orders": len(acc.get("orders") or []),
            "buys": len(buys),
            "sells": len(sells),
            "closed": int(stats.get("closed_count") or 0),
            "win_rate": stats.get("win_rate"),
            "equity_n": len(acc.get("equity") or []),
            "last_run": acc.get("last_run"),
            "execution": exec_h,
            "graduation": {
                "ready": gv.get("ready"),
                "action": gv.get("action"),
                "reason": gv.get("reason"),
                "checks": [
                    {
                        "key": c.get("key"),
                        "pass": c.get("pass"),
                        "label": c.get("label"),
                        "value": c.get("value"),
                    }
                    for c in (gv.get("checks") or [])
                ],
            },
            "sample_buys": [
                {
                    "date": t.get("date"),
                    "code": t.get("code"),
                    "name": t.get("name"),
                    "price": t.get("price"),
                    "reason": t.get("reason"),
                }
                for t in buys[:5]
            ],
            "sample_sells": [
                {
                    "date": t.get("date"),
                    "code": t.get("code"),
                    "name": t.get("name"),
                    "price": t.get("price"),
                    "pnl_pct": t.get("pnl_pct"),
                    "reason": t.get("reason"),
                }
                for t in sells[:5]
            ],
        }
        summary["strategies"][sid] = row
        print(
            f"  nav={row['nav']} pnl={row['pnl_pct']}% closed={row['closed']} "
            f"wr={row['win_rate']} buys={row['buys']} sells={row['sells']} "
            f"eq={row['equity_n']} fill={exec_h.get('fill_rate')} "
            f"grad={row['graduation']['action']} ({row['elapsed_sec']}s)",
            flush=True,
        )
        print(f"  reason: {row['graduation']['reason']}", flush=True)

    summary["elapsed_sec"] = round(time.monotonic() - t0, 1)
    out = ROOT / "data" / "paper_sim_flow.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=str),
                   encoding="utf-8")
    print(f"DONE {summary['elapsed_sec']}s -> {out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
