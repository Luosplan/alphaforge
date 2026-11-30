"""移动止盈 A/B：固定 stop/tp/time_stop，只扫 trail_give（回吐峰值浮盈的比例）。

分两段看：前 70% 调参，后 30% 检验。250 天全窗口挑最优本身就是拟合，
后段结论只允许说「没变差」，不写「更好」。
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

GIVES = (0.0, 0.3, 0.5, 0.7, 1.0)


def stat(rep: dict, panel) -> dict:
    m = rep.get("metrics") or {}
    lots = round_trips(panel, rep.get("trades") or [])
    worst = min((x["final_pct"] for x in lots), default=0.0)
    give = statistics.fmean([x["giveback"] for x in lots]) if lots else 0.0
    reasons: dict[str, int] = {}
    for x in lots:
        reasons[x["exit_reason"]] = reasons.get(x["exit_reason"], 0) + 1
    return {
        "ret": round((m.get("total_return") or 0) * 100, 2),
        "dd": round((m.get("max_drawdown") or 0) * 100, 2),
        "wr": m.get("win_rate") or 0.0,
        "pf": m.get("profit_factor") or 0.0,
        "n": len(lots),
        "worst": round(worst, 2),
        "give": round(give, 2),
        "hold": m.get("avg_hold_days") or 0.0,
        "trail": reasons.get("移动止盈", 0),
    }


def line(tag: str, s: dict) -> str:
    return (f"{tag:>12s} ret={s['ret']:>7.2f}% dd={s['dd']:>7.2f}% "
            f"wr={s['wr']:>5.1f}% pf={s['pf']:>4.2f} n={s['n']:>3d} "
            f"worst={s['worst']:>7.2f}% give={s['give']:>6.2f}% "
            f"hold={s['hold']:>4.1f} trail={s['trail']:>2d}")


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
    cut = int(panel.n * 0.7)
    head = bt.slice_panel(panel, 0, cut)
    tail = bt.slice_panel(panel, cut, panel.n)
    print(f"panel {panel.dates[0]}..{panel.dates[-1]} 切点 {panel.dates[cut]}", flush=True)

    for sid in ("daban", "second", "trend", "dayvol"):
        spec = copy.deepcopy(STRATEGY_MAP[sid])
        print(f"\n=== {sid} ===  stop={spec.get('stop_atr')} tp1={spec.get('tp1_atr')} "
              f"tp2={spec.get('tp2_atr')} ts={spec.get('time_stop')}", flush=True)
        for give in GIVES:
            rep = bt.run_backtest(mkt, spec, panel=panel, capital=1e6,
                                  params={"trail_give": give}, profile=profile)
            print(line(f"give={give}", stat(rep, panel)), flush=True)
        print("  -- 前 70%（调参段）--", flush=True)
        for give in GIVES:
            rep = bt.run_backtest(mkt, spec, panel=head, capital=1e6,
                                  params={"trail_give": give}, profile=profile)
            print(line(f"give={give}", stat(rep, head)), flush=True)
        print("  -- 后 30%（样本外）--", flush=True)
        for give in GIVES:
            rep = bt.run_backtest(mkt, spec, panel=tail, capital=1e6,
                                  params={"trail_give": give}, profile=profile)
            print(line(f"give={give}", stat(rep, tail)), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
