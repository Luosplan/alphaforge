"""数据修复后：跑四条内置策略回测 + 样本外验证。"""
from __future__ import annotations
import copy, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
for p in ("packages/core", "packages/data", "packages/engine", "packages/api"):
    sys.path.insert(0, str(ROOT / p))

from alphaforge_engine.market import get_market, reset_market
from alphaforge_engine.selector import STRATEGY_MAP
from alphaforge_engine import backtest as bt
from alphaforge_api.deps import store

def line(tag, m):
    return (f"{tag}  收益={m['total_return']*100:+6.2f}%  年化={m.get('annual_return',0)*100:+6.2f}%  "
            f"胜率={m['win_rate']:5.1f}%  回撤={m['max_drawdown']*100:+6.2f}%  "
            f"卡玛={m.get('calmar'):5.2f}  笔数={m.get('closed_count')}")

def show(sid, days):
    spec = copy.deepcopy(STRATEGY_MAP[sid])
    rep = bt.run_backtest(mkt, spec, days=days, max_codes=600,
                          capital=1_000_000.0, profile=profile)
    print("  " + line(f"{sid:8} {days}d", rep["metrics"]), flush=True)

if __name__ == "__main__":
    reset_market()
    mkt = get_market()
    profile = store().profile()
    for sid in ("daban", "second", "trend", "dayvol"):
        t0 = time.monotonic()
        show(sid, 480)
        show(sid, 250)
        print(f"    ({time.monotonic()-t0:.1f}s)", flush=True)
