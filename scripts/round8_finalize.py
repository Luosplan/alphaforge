"""Reset accounts from STRATEGY_MAP, paper catch-up 45d, backtest+evolve readout."""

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
    from alphaforge_engine import backtest as bt, harness, paper
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_api.lab_store import get_lab
    from alphaforge_api.deps import store
    from alphaforge_api.routers import lab as lab_router

    t0 = time.monotonic()
    paper.MAX_CATCHUP = 50
    reset_market()
    mkt = get_market()
    profile = store().profile()
    lab = get_lab()
    dates = list(mkt.dates)
    start_last = dates[max(0, len(dates) - 46)].isoformat()

    summary = {"strategies": {}}
    for sid in STRATEGIES:
        spec = dict(STRATEGY_MAP[sid])
        acc = paper.empty_account(sid, spec.get("name") or sid, spec)
        acc["last_run"] = start_last
        lab.put_account(acc)
        acc, info = paper.step(mkt, acc, profile)
        lab.put_account(acc)
        snap = paper.snapshot(mkt, acc)
        sum_ = snap.get("summary") or {}
        gv = harness.graduate_verdict(snap)
        live = lab_router._live_spec(sid)
        rep = bt.run_backtest(
            mkt, live, days=750, capital=1_000_000.0,
            params=lab_router._live_params(sid), profile=profile,
        )
        lab.put_backtest(sid, rep)
        m = rep["metrics"]
        try:
            evo = lab_router.run_evolve_blocking(sid, apply=False)
        except Exception as exc:  # noqa: BLE001
            evo = {"error": f"{type(exc).__name__}: {exc}"}
        row = {
            "spec_ts": live.get("time_stop"),
            "spec_sent": live.get("sent_min_top"),
            "spec_gap": live.get("gap_band"),
            "spec_tp2": live.get("tp2_atr"),
            "backtest": {
                "ret": m.get("total_return"),
                "wr": m.get("win_rate"),
                "dd": m.get("max_drawdown"),
                "cal": m.get("calmar"),
                "pf": m.get("profit_factor"),
                "n": m.get("closed_count"),
                "ann": m.get("annual_return"),
            },
            "paper": {
                "nav": sum_.get("nav"),
                "positions": len(acc.get("positions") or []),
                "orders": len(acc.get("orders") or []),
                "closed": len(acc.get("trades") or []),
                "equity_n": len(acc.get("equity") or []),
                "last_run": acc.get("last_run"),
            },
            "graduation": {
                "ready": gv.get("ready"),
                "action": gv.get("action"),
                "reason": gv.get("reason"),
            },
            "evolve": {
                "action": evo.get("action"),
                "edge": evo.get("edge"),
                "reason": evo.get("reason"),
            },
        }
        summary["strategies"][sid] = row
        print(
            f"{sid:8} ret={row['backtest']['ret']} wr={row['backtest']['wr']} "
            f"dd={row['backtest']['dd']} | paper nav={row['paper']['nav']} "
            f"closed={row['paper']['closed']} eq={row['paper']['equity_n']} "
            f"grad={row['graduation']['action']} edge={row['evolve']['edge']}",
            flush=True,
        )

    summary["elapsed_sec"] = round(time.monotonic() - t0, 1)
    out = ROOT / "data" / "round9_final.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"DONE {summary['elapsed_sec']}s -> {out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
