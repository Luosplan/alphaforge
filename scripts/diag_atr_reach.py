"""查 ATR 与止盈档位的距离：为什么大部分仓位只能靠时间止损离场。"""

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
    ci_of = {c: i for i, c in enumerate(panel.codes)}

    for sid in ("daban", "second", "trend", "dayvol"):
        spec = copy.deepcopy(STRATEGY_MAP[sid])
        rep = bt.run_backtest(mkt, spec, panel=panel, capital=1e6, profile=profile)
        lots = round_trips(panel, rep.get("trades") or [])
        if not lots:
            continue
        atr_pct, tp1_pct, tp2_pct = [], [], []
        for lot in lots:
            ci = ci_of[lot["code"]]
            p = panel.bar[panel.dates.index(lot["d0"])][ci]
            atr = panel.bars[ci]["atr"][p]
            if not atr:
                continue
            a = atr / lot["cost"] * 100
            atr_pct.append(a)
            tp1_pct.append(spec.get("tp1_atr") * a)
            tp2_pct.append(spec.get("tp2_atr") * a)
        peak = [x["peak_pct"] for x in lots]
        hits = sum(1 for x in lots if x["exit_reason"].startswith(("TP", "移动", "保本")))
        print(f"\n=== {sid} n={len(lots)} ===", flush=True)
        print(f"  建仓 ATR  mean={statistics.fmean(atr_pct):.2f}%  "
              f"med={statistics.median(atr_pct):.2f}%", flush=True)
        print(f"  TP1 距离  mean={statistics.fmean(tp1_pct):.2f}%  "
              f"med={statistics.median(tp1_pct):.2f}%  "
              f"(= {spec.get('tp1_atr')} × ATR)", flush=True)
        print(f"  TP2 距离  mean={statistics.fmean(tp2_pct):.2f}%  "
              f"med={statistics.median(tp2_pct):.2f}%", flush=True)
        print(f"  峰值浮盈  mean={statistics.fmean(peak):.2f}%  "
              f"med={statistics.median(peak):.2f}%  max={max(peak):.2f}%", flush=True)
        reached = sum(1 for x, t in zip(lots, tp1_pct) if x["peak_pct"] >= t)
        print(f"  峰值够得着 TP1 的: {reached}/{len(lots)} = {reached/len(lots):.0%}  "
              f"（实际按止盈/保本离场 {hits}/{len(lots)}）", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
