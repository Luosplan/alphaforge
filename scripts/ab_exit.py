"""出场参数敏感性：time_stop（持有上限）与 tp1_atr（第一档止盈距离）。

目的只有一个：判断「一直拿着」到底是亏还是赚，以及止盈档位是否存在真正的
改进空间。不做最优值挑选——250 天、二十几笔成交，挑出来的最优值就是拟合。
"""

from __future__ import annotations

import copy
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in ("packages/core", "packages/data", "packages/engine", "packages/api"):
    sys.path.insert(0, str(ROOT / p))
sys.path.insert(0, str(ROOT / "scripts"))

from sell_giveback import round_trips  # noqa: E402


def stat(rep: dict, panel) -> dict:
    m = rep.get("metrics") or {}
    lots = round_trips(panel, rep.get("trades") or [])
    return {
        "ret": round((m.get("total_return") or 0) * 100, 2),
        "dd": round((m.get("max_drawdown") or 0) * 100, 2),
        "pf": m.get("profit_factor") or 0.0,
        "n": len(lots),
        "worst": round(min((x["final_pct"] for x in lots), default=0.0), 2),
        "peak": round(statistics.fmean([x["peak_pct"] for x in lots]), 2) if lots else 0.0,
        "final": round(statistics.fmean([x["final_pct"] for x in lots]), 2) if lots else 0.0,
        "hold": m.get("avg_hold_days") or 0.0,
    }


def line(tag: str, s: dict) -> str:
    return (f"{tag:>14s} ret={s['ret']:>7.2f}% dd={s['dd']:>7.2f}% pf={s['pf']:>4.2f} "
            f"n={s['n']:>3d} worst={s['worst']:>7.2f}% peak={s['peak']:>6.2f}% "
            f"final={s['final']:>6.2f}% hold={s['hold']:>4.1f}")


def main() -> int:
    from alphaforge_api.deps import store
    from alphaforge_engine import backtest as bt
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine.selector import STRATEGY_MAP

    reset_market()
    mkt = get_market()
    profile = store().profile()
    panel = bt.build_panel(mkt, days=250, max_codes=600,
                           boards=(profile or {}).get("boards"))

    for sid in ("daban", "second", "trend", "dayvol"):
        spec = copy.deepcopy(STRATEGY_MAP[sid])
        base_ts = int(spec.get("time_stop") or bt.DEFAULTS["time_stop"])
        print(f"\n=== {sid} 声明 time_stop={base_ts} tp1={spec.get('tp1_atr')} ===", flush=True)
        for ts in sorted({max(1, base_ts - 2), base_ts, base_ts + 2, base_ts + 5,
                          base_ts + 10}):
            rep = bt.run_backtest(mkt, spec, panel=panel, capital=1e6,
                                  params={"time_stop": ts}, profile=profile)
            print(line(f"time_stop={ts}", stat(rep, panel)), flush=True)
        print("  -- tp1_atr --", flush=True)
        for tp1 in (1.2, 1.6, 2.0, 2.6, 3.0):
            rep = bt.run_backtest(mkt, spec, panel=panel, capital=1e6,
                                  params={"tp1_atr": tp1}, profile=profile)
            print(line(f"tp1_atr={tp1}", stat(rep, panel)), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
