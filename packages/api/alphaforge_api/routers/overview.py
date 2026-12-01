"""概览看板聚合接口：一次请求返回首屏所需的全部数据。"""

from __future__ import annotations

from fastapi import APIRouter, Request

from alphaforge_core.constants import RISK_LIMITS
from alphaforge_engine import paper
from alphaforge_engine.portfolio import benchmark_curve
from alphaforge_engine.selector import strategy_list

from ..deps import market, ok, portfolio, store
from ..lab_store import get_lab

router = APIRouter(prefix="/overview", tags=["overview"])


def _lab_plans() -> list[dict]:
    """与 `/lab/plans` 同源：各策略模拟账户当日计划卡，按左栏顺序摊平。

    总览以前走 `signal.active_plans`（选股 Top-N），和策略页不是同一批卡，
    点进去对不上号。这里直接读 lab 账户，保证首页预览 = 策略页计划卡。
    """
    lab = get_lab()
    accounts = lab.accounts()
    rows = strategy_list(store().strategies())
    rank = {sid: i for i, sid in enumerate(store().lab_order())}
    roster = sorted(rows, key=lambda r: (rank.get(r["id"], len(rank)), rows.index(r)))
    out: list[dict] = []
    for item in roster:
        acc = accounts.get(item["id"])
        if not acc:
            continue
        for p in paper.ensure_order_state(
            acc.get("plans") or [],
            acc.get("positions") or [],
            acc.get("params") or {},
        ):
            out.append(p)
    return out


@router.get("")
def overview(request: Request, days: int = 90):
    engine = market()
    pf = portfolio()

    full_curve = pf["equity_curve"]
    base = full_curve[0]["value"] if full_curve else 1
    curve = full_curve[-days:]
    bench = benchmark_curve(engine, days)
    bench_base = bench[0]["value"] if bench else 1

    plans = _lab_plans()
    # 待成交 = 真挂了单；已进区间 = 现价落在建仓区（与策略页口径一致）
    pending_plans = [p for p in plans if p.get("order_tone") == "brand"]
    triggered = [p for p in plans if p.get("live_status") == "已进入建仓区"]
    as_of = engine.trade_date.isoformat() if engine.trade_date else None

    # 与持仓页 pending 同源：真正挂出、等次日开盘撮合的买/卖委托
    orders = pf.get("pending") or []
    buys = [o for o in orders if o.get("kind") in ("ENTRY", "ADD")]
    sells = [o for o in orders if o.get("kind") == "TRIM"]

    flow = engine.sector_flow()

    alerts = []
    meta = pf.get("meta") or {}
    if meta.get("paper_stale"):
        stale = "、".join(meta.get("stale_accounts") or []) or "部分策略"
        alerts.append({
            "level": "WARN",
            "title": "模拟盘待推进",
            "detail": f"{stale} 尚未推到 {as_of}。挂单不会扣钱入账，请到策略页点「推进模拟盘」。",
        })
    if pf["holdings"]:
        top = max(pf["holdings"], key=lambda h: h["weight"])
        if top["weight"] > RISK_LIMITS["max_single_weight"] * 100:
            alerts.append({
                "level": "WARN",
                "title": "单票集中度超限",
                "detail": f"{top['name']} 占比 {top['weight']:.1f}%，上限 {RISK_LIMITS['max_single_weight'] * 100:.0f}%",
            })
    for alloc in pf["industry_alloc"][:1]:
        if alloc["weight"] > RISK_LIMITS["max_industry_weight"] * 100:
            alerts.append({
                "level": "WARN",
                "title": "行业集中度超限",
                "detail": f"{alloc['name']} 占比 {alloc['weight']:.1f}%，上限 {RISK_LIMITS['max_industry_weight'] * 100:.0f}%",
            })

    ranked = sorted(plans, key=lambda p: float(p.get("confidence") or 0), reverse=True)

    return ok({
        "market": engine.market_overview(),
        "account": pf["summary"],
        "performance": pf["performance"],
        "equity": [
            {"date": p["date"], "nav": round(p["value"] / base * 100, 2)}
            for p in curve
        ],
        "benchmark": [
            {"date": b["date"], "value": round(b["value"] / bench_base * 100, 2)}
            for b in bench
        ],
        "tomorrow": {
            "as_of": as_of,
            "buys": buys,
            "sells": sells,
        },
        "plans": ranked[:4],
        "plan_source": {
            "strategy_id": "lab",
            "strategy_name": "策略模拟盘",
            "as_of": as_of,
            "universe": "lab",
            "universe_size": len(plans),
            "matched_count": len(plans),
            "top_n": 4,
            "notice": "来自各策略模拟账户当日计划卡",
        },
        "plan_stats": {
            "total": len(plans),
            "pending": len(pending_plans),
            "triggered": len(triggered),
            "dismissed": 0,
            "buy_count": len(buys),
            "sell_count": len(sells),
        },
        "sector_flow_top": flow[:4],
        "sector_flow_bottom": flow[-2:],
        "industry_alloc": pf["industry_alloc"],
        "holdings": pf["holdings"][:5],
        "alerts": alerts,
        "trade_date": as_of,
        "meta": meta,
    })
