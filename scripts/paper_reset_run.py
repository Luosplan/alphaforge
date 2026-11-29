"""Reset all strategy paper accounts from STRATEGY_MAP and catch-up ~45d.

This is the live-path scoreboard: select → next-open buy → exit.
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

STRATEGIES = ("daban", "second", "dayvol", "trend")


def main() -> int:
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine import paper, harness, backtest as bt
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_api.lab_store import get_lab
    from alphaforge_api.deps import store

    t0 = time.monotonic()
    # 80 日：打板类在 45 日冷窗样本过薄，拉长才看得见真实胜率/收益。
    paper.MAX_CATCHUP = 90
    reset_market()
    mkt = get_market()
    profile = store().profile()
    lab = get_lab()
    dates = [d.isoformat() for d in mkt.dates]
    start_last = dates[max(0, len(dates) - 80)]

    out: dict = {"start_last": start_last, "strategies": {}}
    for sid in STRATEGIES:
        spec = copy.deepcopy(STRATEGY_MAP[sid])
        acc = paper.empty_account(sid, spec.get("name") or sid, spec)
        acc["last_run"] = start_last
        lab.put_account(acc)
        acc, info = paper.step(mkt, acc, profile)
        lab.put_account(acc)
        snap = paper.snapshot(mkt, acc)
        sum_ = snap.get("summary") or {}
        stats = snap.get("statistics") or {}
        gv = harness.graduate_verdict(snap)
        b750 = bt.run_backtest(
            mkt, copy.deepcopy(spec), days=750, max_codes=600,
            capital=1_000_000.0, profile=profile,
        )["metrics"]
        b250 = bt.run_backtest(
            mkt, copy.deepcopy(spec), days=250, max_codes=600,
            capital=1_000_000.0, profile=profile,
        )["metrics"]
        exits: dict[str, int] = {}
        for t in acc.get("trades") or []:
            if (t.get("side") or "").lower() not in ("sell", "s", "trim"):
                continue
            r = str(t.get("reason") or "?")
            exits[r] = exits.get(r, 0) + 1
        row = {
            "spec": {
                "sent_min_top": spec.get("sent_min_top"),
                "time_stop": spec.get("time_stop"),
                "stop_atr": spec.get("stop_atr"),
                "gap_band": spec.get("gap_band"),
                "tp2_atr": spec.get("tp2_atr"),
            },
            "paper": {
                "nav": sum_.get("nav"),
                "pnl_pct": sum_.get("pnl_pct"),
                "closed": stats.get("closed_count"),
                "win_rate": stats.get("win_rate"),
                "positions": len(acc.get("positions") or []),
                "orders": len(acc.get("orders") or []),
                "equity_n": len(acc.get("equity") or []),
                "last_run": acc.get("last_run"),
                "exits": exits,
                "dates_n": len((info or {}).get("dates") or []),
            },
            "graduation": {
                "ready": gv.get("ready"),
                "action": gv.get("action"),
                "reason": gv.get("reason"),
                "checks": [
                    {"label": c.get("label"), "pass": c.get("pass"), "value": c.get("value")}
                    for c in (gv.get("checks") or [])
                ],
            },
            "backtest": {
                "750": {
                    "ret": float(b750["total_return"]),
                    "wr": float(b750["win_rate"]),
                    "dd": float(b750["max_drawdown"]),
                    "n": b750.get("closed_count"),
                },
                "250": {
                    "ret": float(b250["total_return"]),
                    "wr": float(b250["win_rate"]),
                    "dd": float(b250["max_drawdown"]),
                    "n": b250.get("closed_count"),
                },
            },
        }
        out["strategies"][sid] = row
        print(
            f"{sid:8} paper pnl={row['paper']['pnl_pct']}% closed={row['paper']['closed']} "
            f"wr={row['paper']['win_rate']} grad={row['graduation']['action']} | "
            f"750 ret={row['backtest']['750']['ret']:.3f} wr={row['backtest']['750']['wr']:.1f}",
            flush=True,
        )
        print(f"         {row['graduation']['reason']}", flush=True)

    out["elapsed_sec"] = round(time.monotonic() - t0, 1)
    path = ROOT / "data" / "paper_reset_run.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"DONE {out['elapsed_sec']}s -> {path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
