"""AI 分析：把「经验库 + 当前事实」拼成一次对话的材料。

模型没有本项目的数据权限，它看到什么完全取决于这里给了什么。界限与
`aiwatch` 一致：事实只能来自本地行情库与模拟账户，经验只能来自
`data/strategy-docs/*.md` 与复盘《经验》。模型负责组织与归因，不负责发明数字。

经验文档按篇截断：`daban.md` 已有 4.5k 字，四篇全量加持仓明细会顶到一万多字，
而真正影响判断的是最近的参数变更与亏损归因，长尾留给人读。
"""

from __future__ import annotations

SCOPES: dict[str, str] = {
    "market": "大盘与行业",
    "account": "账户与持仓",
    "strategy": "策略与计划",
    "docs": "经验库",
}

DOC_CHARS = 2600
HISTORY_TURNS = 12
POSITION_ROWS = 12
STRATEGY_ROWS = 8
PLAN_ROWS = 12

SYSTEM = (
    "你是 AlphaForge 的 A 股交易分析师。每轮你会收到两块材料：\n"
    "1.【数据】本地行情库与模拟账户此刻的真实数字；\n"
    "2.【经验库】用户自己写的策略经验：试过什么、为什么亏、参数怎么改。\n"
    "材料之外你还能调用工具查行情、K 线、涨停板、公告与财经资讯。\n"
    "回答规则：\n"
    "- 第一句先给结论，后面才是依据；\n"
    "- 材料里没有的数字（现价、涨跌幅、K 线、公告、资讯），先调用工具查；"
    "工具也查不到，才说「数据里没有」，不许凭记忆报价或编造；\n"
    "- 无法确定的代码先 `search_stock` 查，不要猜后缀；\n"
    "- 依据必须引用材料或工具结果里的具体数字或经验条目；\n"
    "- 经验与当前数据冲突时，明说「经验是 X，今天是 Y」，并给出你倾向哪边的理由；\n"
    "- 操作建议必须带条件（价位 / 触发条件 / 仓位），不写「注意风险」这类没有信息量的话；\n"
    "- 不预测涨停与具体涨幅，只谈概率与应对；\n"
    "- 中文，Markdown，短句小标题，默认 400 字内；用户要求展开时才写长。"
)


def parse_scopes(raw: str) -> set[str]:
    """逗号分隔的 scope 字符串 → 合法集合；空串或全非法时给全部。"""
    picked = {part.strip() for part in raw.split(",") if part.strip()}
    valid = picked & set(SCOPES)
    return valid or set(SCOPES)


def _f(v, digits: int = 2) -> str:
    try:
        return f"{float(v):,.{digits}f}"
    except (TypeError, ValueError):
        return "—"


def _s(v, digits: int = 2) -> str:
    try:
        return f"{float(v):+,.{digits}f}"
    except (TypeError, ValueError):
        return "—"


def _market_block(market: dict, flow: list[dict]) -> str:
    idx = market.get("index") or {}
    temp = market.get("temperature") or {}
    # 盘中 `trade_date` 还是上一个交易日（日线 15:00 才写），拿它当标题会出现
    # 「2026-12-01 实时」这种自相矛盾的抬头；快照时间有值就以它为准。
    live_ts = str(market.get("live_ts") or "")
    stamp = live_ts[:16] if live_ts else (market.get("trade_date") or "—")
    lines = [
        f"### 大盘（{stamp}{' 实时' if live_ts else ' 收盘'}）",
        f"- 涨跌：上涨 {market.get('up') or 0} / 下跌 {market.get('down') or 0}"
        f" / 平盘 {market.get('flat') or 0}，"
        f"涨停 {market.get('limit_up') or 0} / 跌停 {market.get('limit_down') or 0}",
        f"- 沪深300 {_f(idx.get('value'))}（{_s(idx.get('change_pct'))}%），"
        f"两市成交 {_f(market.get('amount'), 0)} 亿",
    ]
    if temp:
        lines.append(f"- 市场温度 {temp.get('score')}（{temp.get('label')}）：{temp.get('advice')}")
    inflow = [r for r in (flow or []) if (r.get("net_inflow") or 0) > 0][:5]
    if inflow:
        lines.append(
            "- 行业主力净流入前五（上一交易日）："
            + "；".join(
                f"{r.get('name')} {_f(r.get('net_inflow'), 1)} 亿"
                f"（涨 {_s(r.get('change_pct'))}%）"
                for r in inflow
            )
        )
    return "\n".join(lines)


def _account_block(pf: dict) -> str:
    s = pf.get("summary") or {}
    lines = [
        f"### 账户（各策略模拟盘合并，净值 {_f(s.get('nav'), 0)} 元）",
        f"- 仓位 {_f(s.get('position_ratio'), 1)}%，现金 {_f(s.get('cash'), 0)}，"
        f"今日盈亏 {_s(s.get('day_pnl'), 0)}（{_s(s.get('day_pnl_pct'))}%），"
        f"累计 {_s(s.get('total_pnl_pct'))}%",
    ]
    holdings = pf.get("holdings") or []
    lines.append(f"- 持仓 {len(holdings)} 只：" if holdings else "- 当前空仓")
    for h in holdings[:POSITION_ROWS]:
        lines.append(
            f"  - {h.get('code')} {h.get('name')}：现价 {_f(h.get('price'))}，"
            f"今日 {_s(h.get('change_pct'))}%，成本 {_f(h.get('cost'))}，"
            f"浮盈 {_s(h.get('pnl_pct'))}%，距止损 {_s(h.get('dist_stop_pct'))}%，"
            f"仓位 {_f(h.get('weight'), 1)}%，{h.get('industry') or '行业未知'}"
        )
    pending = pf.get("pending") or []
    if pending:
        lines.append(
            "- 待成交委托："
            + "；".join(
                f"{p.get('name') or p.get('code')} {p.get('kind_label')} "
                f"{p.get('shares')} 股（{p.get('strategy')}）"
                for p in pending[:6]
            )
        )
    return "\n".join(lines)


def _zone(plan: dict) -> str:
    entry = ((plan.get("zones") or {}).get("entry") or {})
    lo, hi = entry.get("low"), entry.get("high")
    if not lo or not hi:
        return "—"
    return f"{_f(lo)}~{_f(hi)}"


def _strategy_block(lab: dict) -> str:
    by_strategy: dict[str, list[dict]] = {}
    for plan in lab.get("plans") or []:
        by_strategy.setdefault(plan.get("strategy_id") or "", []).append(plan)

    lines = [f"### 策略（共 {len(lab.get('strategies') or [])} 条，按左栏顺序）"]
    for row in (lab.get("strategies") or [])[:STRATEGY_ROWS]:
        sid = row.get("id") or ""
        spec = row.get("spec") or {}
        paper = row.get("paper") or {}
        summary = paper.get("summary") or {}
        stats = paper.get("statistics") or {}
        metrics = ((row.get("backtest") or {}).get("metrics") or {})
        parts = [
            f"参数 top_n {spec.get('top_n')} / 行业上限 {spec.get('max_per_industry')}"
            f" / 止损 {spec.get('stop_atr')}×ATR / 止盈 {spec.get('tp1_atr')}×{spec.get('tp2_atr')}"
            f" / 时间止损 {spec.get('time_stop')} 日",
        ]
        if summary:
            parts.append(
                f"模拟盘净值 {_f(summary.get('nav'), 0)}（{_s(summary.get('pnl_pct'))}%）"
                + (f"，平仓 {stats.get('closed_count')} 笔、胜率 "
                   f"{_f(stats.get('win_rate'), 1)}%" if stats.get('closed_count') else "")
            )
        if metrics.get("total_return") is not None:
            parts.append(
                f"回测 收益 {_f(float(metrics['total_return']) * 100, 1)}%"
                f" / 回撤 {_f(float(metrics.get('max_drawdown') or 0) * 100, 1)}%"
                f" / 卡玛 {_f(metrics.get('calmar'))}"
                f" / 胜率 {_f(metrics.get('win_rate'), 1)}%"
            )
        if row.get("generation"):
            parts.append(f"已进化到第 {row['generation']} 代")
        lines.append(f"- {row.get('name') or sid}（{sid}）：" + "；".join(parts))

        plans = by_strategy.get(sid) or []
        for plan in plans[:PLAN_ROWS]:
            lines.append(
                f"  - 今日计划 {plan.get('name') or plan.get('code')}："
                f"{plan.get('signal_label') or plan.get('signal_type') or '—'}，"
                f"建仓区 {_zone(plan)}，{plan.get('order_state') or '未挂单'}"
            )
    return "\n".join(lines)


def _docs_block(docs: list[dict], lessons: str) -> str:
    parts = ["### 经验库（用户自己写的策略经验与复盘）"]
    for doc in docs:
        text = (doc.get("text") or "").strip()
        if not text:
            continue
        if len(text) > DOC_CHARS:
            text = text[:DOC_CHARS] + "\n（后略）"
        parts.append(f"#### {doc.get('name') or doc.get('id')}\n{text}")
    tail = (lessons or "").strip()
    if tail:
        parts.append("#### 复盘累计《经验》\n" + tail[:DOC_CHARS])
    return "\n\n".join(parts) if len(parts) > 1 else ""


def build_context(*, market: dict, flow: list[dict], portfolio: dict | None,
                  lab: dict | None, docs: list[dict], lessons: str,
                  scopes: set[str], as_of: str) -> dict:
    blocks = [
        ("market", "大盘与行业", _market_block(market, flow)),
        ("account", "账户与持仓", _account_block(portfolio) if portfolio else ""),
        ("strategy", "策略与计划", _strategy_block(lab) if lab else ""),
        ("docs", "经验库", _docs_block(docs, lessons)),
    ]
    parts: list[str] = []
    sections: list[dict] = []
    for sid, label, body in blocks:
        if sid not in scopes or not body:
            continue
        parts.append(body)
        sections.append({"id": sid, "label": label, "chars": len(body)})
    text = f"数据时间：{as_of}\n\n" + "\n\n".join(parts)
    return {"text": text, "chars": len(text), "sections": sections}


def messages(context: str, history: list[dict]) -> list[dict]:
    return [
        {"role": "system", "content": SYSTEM},
        {"role": "system", "content": "【材料】\n" + context},
        *history[-HISTORY_TURNS:],
    ]
