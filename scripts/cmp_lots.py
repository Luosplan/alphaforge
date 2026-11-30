"""看某个出场参数下逐笔收益分布：确认改善是普遍的还是靠一两只大票。"""

from __future__ import annotations

import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in ("packages/core", "packages/data", "packages/engine", "packages/api"):
    sys.path.insert(0, str(ROOT / p))
sys.path.insert(0, str(ROOT / "scripts"))

from sell_giveback import round_trips  # noqa: E402

CASES = {0.0: {}, 0.7: {"trail_give": 0.7}}


def main() -> int:
    from alphaforge_api.deps import store
    from alphaforge_engine import backtest as bt
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine.selector import STRATEGY_MAP

    sid = sys.argv[1] if len(sys.argv) > 1 else "daban"
    reset_market()
    mkt = get_market()
    profile = store().profile()
    panel = bt.build_panel(mkt, days=250, max_codes=600,
                           boards=(profile or {}).get("boards"))
    spec = copy.deepcopy(STRATEGY_MAP[sid])
    for tag, params in CASES.items():
        rep = bt.run_backtest(mkt, spec, panel=panel, capital=1e6,
                              params=params, profile=profile)
        lots = round_trips(panel, rep.get("trades") or [])
        lots.sort(key=lambda x: -x["final_pct"])
        print(f"\n=== {sid} trail_give={tag} n={len(lots)} ===", flush=True)
        for x in lots:
            print(f"  {x['code']} {x['d0']}  最终 {x['final_pct']:>7.2f}%  "
                  f"峰值 {x['peak_pct']:>6.2f}%  持 {x['hold_days']} 天  "
                  f"{x['exit_reason']}", flush=True)
        pnl = sorted((x["final_pct"] for x in lots), reverse=True)
        print(f"  合计(点): {sum(pnl):.1f}  前三名: "
              f"{[round(v, 1) for v in pnl[:3]]}  去掉前三: {sum(pnl[3:]):.1f}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
