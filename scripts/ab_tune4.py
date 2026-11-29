"""第三轮 A/B：吸取 round2 经验后的下一刀。

已钉死、本轮不再回头：
- 打板/一进二：ind≥2 + ts7（ind3 / gap[2,6] / vr≥1.5 已否）
- 日波：红盘回流骨架（追涨 / pullback 权重 / 突破续写已否）
- 波段：收紧过滤翻负，不再砍池子

本轮假设：
1. 打板 edge 在出手价与情绪位置 → 微调 gap 上沿 / 行业分散 / ATR / 只做二板
2. 波段样本外 edge 崩 → 缩短持仓、加资金确认、防末段，换稳健不换爆发
3. 日波 n≈24 太薄 → 在红盘骨架上略放宽，换样本密度，看期望是否还在
"""

from __future__ import annotations

import copy
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in ("packages/core", "packages/data", "packages/engine", "packages/api"):
    sys.path.insert(0, str(ROOT / p))


def go(mkt, profile, sid: str, name: str, spec: dict) -> None:
    from alphaforge_engine import backtest as bt
    t0 = time.monotonic()
    r = bt.run_backtest(
        mkt, spec, days=750, max_codes=600, capital=1_000_000.0, profile=profile,
    )
    m = r["metrics"]
    print(
        f"{sid:8} {name:22} "
        f"ret={m['total_return']!s:>8} ann={m['annual_return']!s:>8} "
        f"dd={m['max_drawdown']!s:>8} wr={m['win_rate']!s:>6} "
        f"cal={m['calmar']!s:>7} pf={m['profit_factor']!s:>5} "
        f"n={m['closed_count']!s:>4} {time.monotonic() - t0:4.1f}s",
        flush=True,
    )


def main() -> int:
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_api.deps import store

    reset_market()
    mkt = get_market()
    profile = store().profile()

    daban = STRATEGY_MAP["daban"]
    second = STRATEGY_MAP["second"]
    trend = STRATEGY_MAP["trend"]
    dayvol = STRATEGY_MAP["dayvol"]

    # ---- 打板：在 ind2_ts7 基线上挖
    for name, patch in [
        ("baseline", {}),
        ("gap1_5", {"gap_band": [1, 5]}),
        ("gap1_6", {"gap_band": [1, 6]}),
        ("mpi1", {"max_per_industry": 1}),
        ("top2", {"top_n": 2}),
        ("board2only", {"pool_limit_min": 2, "pool_limit_max": 2}),
        ("istr_0", {"filters": daban["filters"] + [
            {"field": "ind_strength", "op": ">=", "value": 0},
        ]}),
        ("istr_1", {"filters": daban["filters"] + [
            {"field": "ind_strength", "op": ">=", "value": 1},
        ]}),
        ("atr_wide", {"stop_atr": 2.0, "tp1_atr": 2.5, "tp2_atr": 4.0}),
        ("atr_tight", {"stop_atr": 1.2, "tp1_atr": 1.5, "tp2_atr": 3.0}),
        ("ts5_keep", {"time_stop": 5}),
        ("mpi1_gap16", {"max_per_industry": 1, "gap_band": [1, 6]}),
    ]:
        spec = copy.deepcopy(daban)
        spec.update(patch)
        go(mkt, profile, "daban", name, spec)

    for name, patch in [
        ("baseline", {}),
        ("gap1_5", {"gap_band": [1, 5]}),
        ("gap1_6", {"gap_band": [1, 6]}),
        ("mpi1", {"max_per_industry": 1}),
        ("top2", {"top_n": 2}),
        ("atr_wide", {"stop_atr": 2.0, "tp1_atr": 2.5, "tp2_atr": 4.0}),
        ("mpi1_gap16", {"max_per_industry": 1, "gap_band": [1, 6]}),
    ]:
        spec = copy.deepcopy(second)
        spec.update(patch)
        go(mkt, profile, "second", name, spec)

    # ---- 波段：换稳健，不追 in-sample 爆发
    for name, patch in [
        ("baseline", {}),
        ("ts5", {"time_stop": 5}),
        ("ts6", {"time_stop": 6}),
        ("flow", {"filters": trend["filters"] + [
            {"field": "mainflow", "op": ">", "value": 0},
        ]}),
        ("mom5_10", {"filters": [
            {"field": "mom5", "op": "<=", "value": 10},
            {"field": "mom60", "op": "<=", "value": 45},
            {"field": "volratio", "op": ">=", "value": 1.3},
            {"field": "mom20", "op": ">=", "value": 8},
            {"field": "above_ma20", "op": "is", "value": True},
        ]}),
        ("pb3", {"filters": trend["filters"] + [
            {"field": "pullback5", "op": "<=", "value": 3},
        ]}),
        ("ma60", {"market_ma": 60}),
        ("stop_tight", {"stop_atr": 1.5, "tp1_atr": 2.0, "tp2_atr": 3.5}),
        ("ts5_flow", {
            "time_stop": 5,
            "filters": trend["filters"] + [
                {"field": "mainflow", "op": ">", "value": 0},
            ],
        }),
        ("ts5_mom5_10", {
            "time_stop": 5,
            "filters": [
                {"field": "mom5", "op": "<=", "value": 10},
                {"field": "mom60", "op": "<=", "value": 45},
                {"field": "volratio", "op": ">=", "value": 1.3},
                {"field": "mom20", "op": ">=", "value": 8},
                {"field": "above_ma20", "op": "is", "value": True},
            ],
        }),
    ]:
        spec = copy.deepcopy(trend)
        spec.update(patch)
        go(mkt, profile, "trend", name, spec)

    # ---- 日波：红盘骨架上换样本密度
    red = [
        {"field": "amp5", "op": ">=", "value": 3.5},
        {"field": "amp5", "op": "<=", "value": 10},
        {"field": "amount", "op": ">=", "value": 1.0},
        {"field": "change_pct", "op": "<", "value": 0},
        {"field": "change_pct", "op": ">=", "value": -5},
        {"field": "volratio", "op": ">=", "value": 1.3},
        {"field": "mainflow", "op": ">", "value": 0},
        {"field": "above_ma20", "op": "is", "value": True},
        {"field": "limit_up", "op": "is", "value": False},
    ]
    for name, patch in [
        ("baseline", {}),
        ("soft_amp3", {"filters": [
            {**f, "value": 3.0} if f["field"] == "amp5" and f["op"] == ">=" else f
            for f in red
        ]}),
        ("soft_amt08", {"filters": [
            {**f, "value": 0.8} if f["field"] == "amount" else f for f in red
        ]}),
        ("soft_chg6", {"filters": [
            {**f, "value": -6} if f["field"] == "change_pct" and f["op"] == ">=" else f
            for f in red
        ]}),
        ("soft_combo", {"filters": [
            {"field": "amp5", "op": ">=", "value": 3.0},
            {"field": "amp5", "op": "<=", "value": 10},
            {"field": "amount", "op": ">=", "value": 0.8},
            {"field": "change_pct", "op": "<", "value": 0},
            {"field": "change_pct", "op": ">=", "value": -6},
            {"field": "volratio", "op": ">=", "value": 1.2},
            {"field": "mainflow", "op": ">", "value": 0},
            {"field": "above_ma20", "op": "is", "value": True},
            {"field": "limit_up", "op": "is", "value": False},
        ]}),
        ("flow05", {"filters": [
            {**f, "value": 0.5} if f["field"] == "mainflow" else f for f in red
        ]}),
        ("flow1", {"filters": [
            {**f, "value": 1.0} if f["field"] == "mainflow" else f for f in red
        ]}),
        ("top2", {"top_n": 2}),
        ("ma0", {"market_ma": 0}),
        ("ma120", {"market_ma": 120}),
        ("atr_asym", {"stop_atr": 1.2, "tp1_atr": 2.5, "tp2_atr": 4.0}),
        ("ts3", {"time_stop": 3}),
    ]:
        spec = copy.deepcopy(dayvol)
        spec.update(patch)
        go(mkt, profile, "dayvol", name, spec)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
