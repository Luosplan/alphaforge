"""量化「浮盈回吐」：每笔交易的最大浮盈 vs 最终收益。

只读回测流水做配对，不改撮合代码——先在真实成交序列上量出回吐有多大，
再决定是加移动止盈、分级止盈还是缩短持仓，避免又变成拍脑袋调参。
"""

from __future__ import annotations

import copy
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in ("packages/core", "packages/data", "packages/engine", "packages/api"):
    sys.path.insert(0, str(ROOT / p))


def round_trips(panel, trades: list[dict]) -> list[dict]:
    """把 BUY / SELL 流水按代码配成完整回合，附带持仓期内的最高价。"""
    open_lots: dict[str, list[dict]] = defaultdict(list)
    out: list[dict] = []
    index = {c: i for i, c in enumerate(panel.codes)}
    for t in trades:
        code = t["code"]
        if t["side"] == "BUY":
            open_lots[code].append({"code": code, "d0": t["date"], "cost": t["price"],
                                    "shares": t["shares"], "exits": []})
            continue
        lots = open_lots.get(code)
        if not lots:
            continue
        lot = lots[0]
        lot["exits"].append(t)
        if abs(sum(e["shares"] for e in lot["exits"]) - lot["shares"]) < 1:
            lots.pop(0)
            out.append(lot)
            if not lots:
                open_lots.pop(code, None)
    # 未平仓的不算：它们的浮盈还在账上，不是回吐。
    ci_of = index
    for lot in out:
        ci = ci_of[lot["code"]]
        i0 = panel.dates.index(lot["d0"])
        i1 = panel.dates.index(lot["exits"][-1]["date"])
        bars = panel.bars[ci]
        # 只统计「确实持仓过盘中」的日子：时间止损、未封板离场都是开盘就走，
        # 当天的高点在你卖出之后才出现，算进来会把回吐量凭空放大。
        peak, peak_i = lot["cost"], i0
        for d in range(i0, i1):
            p = panel.bar[d][ci]
            if p < 0:
                continue
            if bars["h"][p] > peak:
                peak, peak_i = bars["h"][p], d
        qty = sum(e["shares"] for e in lot["exits"])
        got = sum(e["price"] * e["shares"] for e in lot["exits"]) / qty
        peak = max(peak, got)
        lot["peak_pct"] = (peak / lot["cost"] - 1) * 100
        lot["final_pct"] = (got / lot["cost"] - 1) * 100
        lot["giveback"] = lot["peak_pct"] - lot["final_pct"]
        lot["peak_day"] = peak_i - i0
        lot["hold_days"] = i1 - i0
        lot["after_peak"] = i1 - peak_i
        lot["exit_reason"] = lot["exits"][-1]["reason"]
    return out


def report(sid: str, lots: list[dict]) -> None:
    if not lots:
        print(f"\n### {sid}: 无成交", flush=True)
        return
    peak = [x["peak_pct"] for x in lots]
    final = [x["final_pct"] for x in lots]
    give = [x["giveback"] for x in lots]
    print(f"\n### {sid}  n={len(lots)}", flush=True)
    print(f"  最大浮盈  mean={statistics.fmean(peak):+.2f}%  med={statistics.median(peak):+.2f}%",
          flush=True)
    print(f"  最终收益  mean={statistics.fmean(final):+.2f}%  med={statistics.median(final):+.2f}%",
          flush=True)
    print(f"  回吐      mean={statistics.fmean(give):+.2f}%  med={statistics.median(give):+.2f}%",
          flush=True)
    turn = [x for x in lots if x["peak_pct"] > 3 and x["final_pct"] < 0]
    big = [x for x in lots if x["peak_pct"] > 10 and x["final_pct"] < x["peak_pct"] * 0.4]
    print(f"  浮盈>3% 最后亏钱: {len(turn)}/{len(lots)} = {len(turn)/len(lots):.0%}", flush=True)
    print(f"  浮盈>10% 却只拿到不到四成: {len(big)}/{len(lots)} = {len(big)/len(lots):.0%}",
          flush=True)
    after = [x["after_peak"] for x in lots if x["peak_pct"] > 3]
    if after:
        print(f"  见顶后还拿 {statistics.fmean(after):.1f} 天 (med {statistics.median(after):.0f})",
              flush=True)
    by_reason: dict[str, list[dict]] = defaultdict(list)
    for x in lots:
        by_reason[x["exit_reason"]].append(x)
    print("  按离场原因:", flush=True)
    for reason, bucket in sorted(by_reason.items(), key=lambda kv: -len(kv[1])):
        print(f"    {reason:8s} n={len(bucket):3d}  "
              f"peak={statistics.fmean([b['peak_pct'] for b in bucket]):+6.2f}%  "
              f"final={statistics.fmean([b['final_pct'] for b in bucket]):+6.2f}%  "
              f"give={statistics.fmean([b['giveback'] for b in bucket]):+6.2f}%", flush=True)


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
    print(f"panel {panel.dates[0]}..{panel.dates[-1]} n={panel.n} codes={panel.ncodes}",
          flush=True)
    for sid in ("daban", "second", "trend", "dayvol"):
        spec = copy.deepcopy(STRATEGY_MAP[sid])
        rep = bt.run_backtest(mkt, spec, panel=panel, capital=1e6, profile=profile)
        m = rep.get("metrics") or {}
        print(f"\n{sid}: ret={m.get('total_return')} dd={m.get('max_drawdown')} "
              f"wr={m.get('win_rate')} pf={m.get('profit_factor')} "
              f"n={m.get('closed_count')}", flush=True)
        report(sid, round_trips(panel, rep.get("trades") or []))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
