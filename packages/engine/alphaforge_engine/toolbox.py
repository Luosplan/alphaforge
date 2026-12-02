"""AI 分析的工具箱：模型可以主动查的只读接口。

为什么不是「让模型自己发 HTTP」
------------------------------
模型的输入只有我们拼好的那一段材料，问到材料之外（某只票现价、今天有没有
公告）只能说「数据里没有」。把这些查询做成工具后，由它决定查什么；但能查
什么是这里定的：白名单函数，参数只有代码 / 关键词 / 天数，没有 URL 参数，
也没有任何写操作。每次调用都会转成 SSE `tool` 事件，用户看得见它查了什么。

结果统一裁到 `MAX_RESULT_CHARS`：一只票几十根 K 线喂进去，模型读不完还挤占
上下文，它真正需要的是「近 20 日走势 + ATR」这个量级。
"""

from __future__ import annotations

import json
import time
from typing import Callable

from alphaforge_core.universe import pc
from alphaforge_data.sources import eastmoney

MAX_RESULT_CHARS = 4000

TOOLS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "search_stock",
            "description": "按名称 / 代码 / 拼音查 A 股标的，返回代码、名称、行业。"
                           "用户只说了股票名（如「川润」「中科金财」）时，先调这个拿代码。",
            "parameters": {
                "type": "object",
                "properties": {"keyword": {"type": "string", "description": "股票名、6 位代码或拼音首字母"}},
                "required": ["keyword"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_quote",
            "description": "查个股实时行情：现价、涨跌幅、今开/最高/最低、成交额、换手、"
                           "涨跌停价。材料里没有某只票的当前价格时用它。",
            "parameters": {
                "type": "object",
                "properties": {
                    "codes": {
                        "type": "array", "items": {"type": "string"},
                        "description": "6 位代码，可带后缀（002272 / 002272.SZ），一次最多 8 只",
                    },
                },
                "required": ["codes"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_kline",
            "description": "查个股近 N 个交易日日线摘要（收盘、涨跌幅、最高最低、成交额）"
                           "并附 ATR14 / MA20 / 20 日高低点。算浮盈、止损距离、趋势时用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {"type": "string", "description": "6 位代码"},
                    "days": {"type": "integer", "description": "5~60，默认 20"},
                },
                "required": ["code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_limit_up",
            "description": "今日涨停板：按连板数分层的个股、封单、成交额。判断打板环境与"
                           "某只票在梯队里的位置时用。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_portfolio",
            "description": "当前所有模拟账户合并后的持仓明细：成本、现价、浮盈、"
                           "距止损、仓位、待成交委托。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_plans",
            "description": "今日各策略的计划卡：标的、建仓区、委托状态、所属策略。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_announcements",
            "description": "查个股最近公告（东方财富，联网）。判断有没有业绩、减持、"
                           "问询等事件时用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {"type": "string", "description": "6 位代码"},
                    "limit": {"type": "integer", "description": "1~20，默认 8"},
                },
                "required": ["code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_news",
            "description": "联网检索财经资讯（东方财富全文搜索，按时间倒序），"
                           "只返回标题、摘要与链接。查政策、行业催化、个股新闻时用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "keyword": {"type": "string", "description": "关键词，如「川润股份」「算力」"},
                    "limit": {"type": "integer", "description": "1~15，默认 8"},
                },
                "required": ["keyword"],
            },
        },
    },
]


def _num(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _full_code(raw: str) -> str:
    """6 位代码补后缀。模型经常只给 `002272`，而库里所有查询都按 `002272.SZ` 存。"""
    text = str(raw or "").strip().upper()
    if not text or "." in text:
        return text
    if len(text) == 6 and text.isdigit():
        if text[0] in "69":
            return f"{text}.SH"
        if text[0] in "48":
            return f"{text}.BJ"
        return f"{text}.SZ"
    return text


def _limit_prices(code: str, prev_close: float, is_st: bool) -> tuple[float, float]:
    band = pc(code, is_st)
    return round(prev_close * (1 + band), 2), round(prev_close * (1 - band), 2)


def _atr(bars: list[dict], days: int = 14) -> float:
    if len(bars) < 2:
        return 0.0
    spans = []
    for i in range(1, len(bars)):
        high, low = _num(bars[i]["high"]), _num(bars[i]["low"])
        prev = _num(bars[i - 1]["close"])
        spans.append(max(high - low, abs(high - prev), abs(low - prev)))
    tail = spans[-days:]
    return round(sum(tail) / len(tail), 2) if tail else 0.0


class Toolbox:
    def __init__(self, engine, *, portfolio: Callable[[], dict] | None = None,
                 plans: Callable[[], list[dict]] | None = None):
        self.engine = engine
        self._portfolio = portfolio
        self._plans = plans

    @staticmethod
    def schemas() -> list[dict]:
        return TOOLS

    def run(self, name: str, arguments: str) -> dict:
        """执行一次工具调用。返回值里的 `text` 就是回灌给模型的原文。"""
        started = time.monotonic()
        handler = self._handlers().get(name)
        if handler is None:
            return self._failed(f"没有这个工具：{name}", started)
        try:
            args = json.loads(arguments or "{}")
        except json.JSONDecodeError:
            return self._failed("参数不是合法 JSON", started)
        if not isinstance(args, dict):
            return self._failed("参数必须是对象", started)
        try:
            data, summary = handler(args)
        except Exception as exc:                       # noqa: BLE001 - 上游/网络什么都可能抛
            return self._failed(f"{type(exc).__name__}: {exc}", started)

        text = json.dumps(data, ensure_ascii=False)
        if len(text) > MAX_RESULT_CHARS:
            text = text[:MAX_RESULT_CHARS] + "…（已截断）"
        return {"ok": True, "ms": round((time.monotonic() - started) * 1000),
                "summary": summary, "text": text}

    @staticmethod
    def _failed(reason: str, started: float) -> dict:
        return {"ok": False, "ms": round((time.monotonic() - started) * 1000),
                "summary": "查询失败",
                "text": json.dumps({"ok": False, "error": reason}, ensure_ascii=False)}

    def _handlers(self) -> dict[str, Callable[[dict], tuple[object, str]]]:
        return {
            "search_stock": self._search_stock,
            "get_quote": self._quote,
            "get_kline": self._kline,
            "get_limit_up": self._limit_up,
            "get_portfolio": self._portfolio_rows,
            "get_plans": self._plan_rows,
            "get_announcements": self._announcements,
            "search_news": self._news,
        }

    def _search_stock(self, args: dict):
        keyword = str(args.get("keyword") or "").strip()
        if not keyword:
            raise ValueError("keyword 不能为空")
        rows = self.engine.search(keyword, 6)
        data = [{"code": r["code"], "name": r["name"], "industry": r.get("industry") or ""}
                for r in rows]
        summary = f"{len(data)} 条匹配" + (f"：{data[0]['name']} {data[0]['code']}" if data else "")
        return data, summary

    def _quote(self, args: dict):
        codes = [c for c in (_full_code(x) for x in (args.get("codes") or [])) if c][:8]
        if not codes:
            raise ValueError("codes 不能为空")
        got = self.engine.live_quotes(list(dict.fromkeys(codes)))
        rows = []
        for item in got.get("items") or []:
            prev = _num(item.get("prev_close"))
            is_st = bool(item.get("is_st"))
            up, down = _limit_prices(item["code"], prev, is_st)
            rows.append({
                "code": item["code"], "name": item.get("name") or "",
                "price": item.get("price"), "change_pct": item.get("change_pct"),
                "prev_close": prev, "open": item.get("open"),
                "high": item.get("high"), "low": item.get("low"),
                "amount_yi": round(_num(item.get("amount")) / 1e8, 2),
                "turnover_rate": item.get("turnover_rate"),
                "limit_up": up, "limit_down": down,
                "live": bool(item.get("live")), "industry": item.get("industry") or "",
            })
        stamp = got.get("as_of") or "库内收盘"
        summary = "；".join(f"{r['name']} {r['price']}（{_signed(r['change_pct'])}%）"
                           for r in rows[:3]) or "没有查到"
        return {"as_of": stamp, "session": got.get("session_label"), "items": rows}, summary

    def _kline(self, args: dict):
        code = _full_code(str(args.get("code") or ""))
        if not code:
            raise ValueError("code 不能为空")
        days = min(max(int(args.get("days") or 20), 5), 60)
        bars = self.engine.bars(code, limit=days + 15, live=True)
        if not bars:
            raise ValueError(f"没有 {code} 的日线")
        closes = [_num(b["close"]) for b in bars]
        rows = []
        for i in range(max(1, len(bars) - days), len(bars)):
            prev = closes[i - 1] or closes[i]
            rows.append({
                "date": bars[i]["date"],
                "close": closes[i],
                "pct": round((closes[i] / prev - 1) * 100, 2) if prev else 0.0,
                "high": bars[i]["high"], "low": bars[i]["low"],
                "amount_yi": round(_num(bars[i]["amount"]) / 1e8, 2),
                "provisional": bool(bars[i].get("provisional")),
            })
        tail20 = closes[-20:]
        data = {
            "code": code,
            "bars": rows,
            "atr14": _atr(bars, 14),
            "ma20": round(sum(tail20) / len(tail20), 2) if tail20 else 0.0,
            "high20": max(_num(b["high"]) for b in bars[-20:]),
            "low20": min(_num(b["low"]) for b in bars[-20:]),
        }
        summary = (f"{code} 近 {len(rows)} 日，收 {rows[-1]['close']}，"
                   f"ATR14 {data['atr14']}，MA20 {data['ma20']}")
        return data, summary

    def _limit_up(self, args: dict):
        from . import zt_board

        got = zt_board.build(self.engine)
        items = sorted(got.get("items") or [],
                       key=lambda r: (-int(r.get("boards") or 1), -float(r.get("score") or 0)))
        data = {
            "date": got.get("date"),
            "total": got.get("total"),
            "max_boards": got.get("max_boards"),
            "tiers": got.get("summary") or [],
            "items": [{
                "code": r["code"], "name": r["name"], "boards": r["boards"],
                "price": r["price"], "change_pct": r["change_pct"],
                "amount_yi": r["amount"], "seal_yi": r.get("seal_fund"),
                "first_seal": r.get("first_seal"), "industry": r.get("industry"),
            } for r in items[:40]],
        }
        return data, f"{got.get('total')} 家涨停，最高 {got.get('max_boards')} 板"

    def _portfolio_rows(self, args: dict):
        if self._portfolio is None:
            raise RuntimeError("账户数据不可用")
        pf = self._portfolio()
        s = pf.get("summary") or {}
        data = {
            "summary": {
                "nav": s.get("nav"), "position_ratio": s.get("position_ratio"),
                "cash": s.get("cash"), "day_pnl": s.get("day_pnl"),
                "day_pnl_pct": s.get("day_pnl_pct"), "total_pnl_pct": s.get("total_pnl_pct"),
            },
            "holdings": [{
                "code": h["code"], "name": h["name"], "price": h["price"],
                "change_pct": h["change_pct"], "cost": h["cost"],
                "pnl_pct": h["pnl_pct"], "dist_stop_pct": h.get("dist_stop_pct"),
                "weight": h["weight"], "industry": h.get("industry"),
                "strategy": h.get("strategy"),
            } for h in (pf.get("holdings") or [])[:12]],
            "pending": [{
                "code": p.get("code"), "name": p.get("name"),
                "kind": p.get("kind_label"), "shares": p.get("shares"),
                "strategy": p.get("strategy"),
            } for p in (pf.get("pending") or [])[:8]],
        }
        return data, f"{len(data['holdings'])} 只持仓，仓位 {s.get('position_ratio')}%"

    def _plan_rows(self, args: dict):
        if self._plans is None:
            raise RuntimeError("计划卡数据不可用")
        plans = self._plans()
        data = [{
            "code": p.get("code"), "name": p.get("name"),
            "strategy": p.get("strategy_name"),
            "signal": p.get("signal_label") or p.get("signal_type"),
            "entry_low": ((p.get("zones") or {}).get("entry") or {}).get("low"),
            "entry_high": ((p.get("zones") or {}).get("entry") or {}).get("high"),
            "stop": ((p.get("zones") or {}).get("stop") or {}).get("high"),
            "order_state": p.get("order_state"),
        } for p in plans[:16]]
        return data, f"{len(plans)} 张计划卡"

    def _announcements(self, args: dict):
        code = str(args.get("code") or "").strip()
        if not code:
            raise ValueError("code 不能为空")
        limit = min(max(int(args.get("limit") or 8), 1), 20)
        rows = eastmoney.announcements(code, limit)
        return rows, f"{len(rows)} 条公告"

    def _news(self, args: dict):
        keyword = str(args.get("keyword") or "").strip()
        if not keyword:
            raise ValueError("keyword 不能为空")
        limit = min(max(int(args.get("limit") or 8), 1), 15)
        rows = eastmoney.search_news(keyword, limit)
        return rows, f"{len(rows)} 条资讯"


def _signed(v) -> str:
    try:
        return f"{float(v):+.2f}"
    except (TypeError, ValueError):
        return "—"
