"""细网格：确认 trail_give 的改善是一段平台还是一根尖刺。

挑最优点等于拟合。只有在相邻档位同向改善时，那个值才算可信。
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

GRID = (0.0, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9)


def stat(rep: dict, panel) -> str:
    m = rep.get("metrics") or {}
    lots = round_trips(panel, rep.get("trades") or [])
    ret = round((m.get("total_return") or 0) * 100, 2)
    dd = round((m.get("max_drawdown") or 0) * 100, 2)
    pf = m.get("profit_factor") or 0.0
    wr = m.get("win_rate") or 0.0
    worst = round(min((x["final_pct"] for x in lots), default=0.0), 2)
    dist = sorted((x["final_pct"] for x in lots), reverse=True)
    core = sum(dist[3:]) if len(dist) > 3 else 0.0
    return (f"ret={ret:>7.2f}% dd={dd:>7.2f}% pf={pf:>4.2f} wr={wr:>5.1f}% "
            f"n={len(lots):>3d} worst={worst:>7.2f}% 去掉前三={core:>6.1f}点")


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

    for sid in sys.argv[1:] or ["daban", "trend"]:
        spec = copy.deepcopy(STRATEGY_MAP[sid])
        print(f"\n=== {sid} === 全窗口", flush=True)
        for give in GRID:
            rep = bt.run_backtest(mkt, spec, panel=panel, capital=1e6,
                                  params={"trail_give": give}, profile=profile)
            print(f"  {give:>4.1f}  {stat(rep, panel)}", flush=True)
        print(f"  -- {sid} 前 70% --", flush=True)
        for give in GRID:
            rep = bt.run_backtest(mkt, spec, panel=head, capital=1e6,
                                  params={"trail_give": give}, profile=profile)
            print(f"  {give:>4.1f}  {stat(rep, head)}", flush=True)
        print(f"  -- {sid} 后 30% --", flush=True)
        for give in GRID:
            rep = bt.run_backtest(mkt, spec, panel=tail, capital=1e6,
                                  params={"trail_give": give}, profile=profile)
            print(f"  {give:>4.1f}  {stat(rep, tail)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
