"""AI 分析对话：材料现拼，模型按需查工具。

材料只覆盖「大盘 / 账户 / 策略 / 经验」四块，问到某只票的现价、今天的公告，
材料里就是没有。所以模型还能调 `toolbox` 里的只读接口（行情、K 线、涨停板、
公告、资讯），自己把缺的那一块补上——但能查什么是白名单定的，参数只有
代码 / 关键词 / 天数，没有任何写操作。

每次提问都重拼一次材料，不复用上一次的：盘中数字在动，用十分钟前的持仓
去回答「现在该不该减仓」比不回答更糟。拼一次的成本是本地 SQL 加一次
实时快照，远低于模型本身的十几秒。
"""

from __future__ import annotations

import json
import queue
import threading
import time
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from alphaforge_engine import analyst, journal, llm, strategy_docs
from alphaforge_engine.toolbox import Toolbox

from ..deps import market, ok, portfolio
from .lab import overview as lab_overview
from .overview import lab_plans

router = APIRouter(prefix="/ai", tags=["ai"])

# 心跳间隔：比浏览器与常见反代的空闲断连阈值（30~60s）小一档，
# 前端用它判断「服务端还在等模型」还是「连接已经没了」。
HEARTBEAT = 10

# 一轮提问里允许的模型往返与工具调用次数。没有上限时，模型遇到查不到的东西
# 会反复换关键词重试，一次提问能烧掉十几轮。
MAX_STEPS = 4
MAX_TOOL_CALLS = 6


class Turn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=6000)


class ChatIn(BaseModel):
    messages: list[Turn] = Field(min_length=1, max_length=40)
    scopes: list[str] = []


def _context(request: Request, scopes: set[str]) -> dict:
    mkt = market()
    overview = mkt.market_overview()
    docs: list[dict] = []
    lessons = ""
    if "docs" in scopes:
        for row in strategy_docs.list_docs():
            docs.append({**row, "text": strategy_docs.read_doc(row["id"]) or ""})
        lessons = journal.lessons_text()
    return analyst.build_context(
        market=overview,
        flow=mkt.sector_flow(),
        portfolio=portfolio() if "account" in scopes else None,
        lab=lab_overview(request)["data"] if "strategy" in scopes else None,
        docs=docs,
        lessons=lessons,
        scopes=scopes,
        as_of=overview.get("live_ts") or overview.get("trade_date") or "未知",
    )


def _body(payload: ChatIn, request: Request) -> tuple[list[dict], dict]:
    scopes = analyst.parse_scopes(",".join(payload.scopes))
    ctx = _context(request, scopes)
    history = [t.model_dump() for t in payload.messages]
    return analyst.messages(ctx["text"], history), ctx


@router.get("/status")
def status(request: Request):
    return ok({**llm.status(),
               "scopes": [{"id": k, "label": v} for k, v in analyst.SCOPES.items()]})


@router.get("/brief")
def brief(request: Request, scopes: str = ""):
    """本次会喂给模型的材料：给界面显示「读了什么」，也给用户自己核对。"""
    ctx = _context(request, analyst.parse_scopes(scopes))
    return ok({"chars": ctx["chars"], "sections": ctx["sections"], "text": ctx["text"]})


def _toolbox() -> Toolbox:
    return Toolbox(market(), portfolio=portfolio, plans=lab_plans)


def _agent(messages: list[dict], box: Toolbox):
    """一轮问答的完整流程：模型要工具就查、查完接着写，直到它不再要。

    `messages` 是就地追加的：工具轮与最终回答必须共享同一段上下文，否则
    模型第二遍会忘了自己刚查过什么，再查一次。
    """
    used = 0
    for _ in range(MAX_STEPS):
        calls: list[dict] = []
        for kind, piece in llm.chat_stream_events(messages, tools=box.schemas()):
            if kind == "delta":
                yield ("delta", piece)
            else:
                calls = piece
        if not calls:
            return
        prepared = [{"id": c.get("id") or f"call_{i}", "name": c.get("name") or "",
                     "arguments": c.get("arguments") or ""}
                    for i, c in enumerate(calls)]
        messages.append({
            "role": "assistant",
            "content": "",
            "tool_calls": [{"id": c["id"], "type": "function",
                            "function": {"name": c["name"], "arguments": c["arguments"]}}
                           for c in prepared],
        })
        for call in prepared:
            if used >= MAX_TOOL_CALLS:
                messages.append({"role": "tool", "tool_call_id": call["id"],
                                 "content": json.dumps(
                                     {"ok": False, "error": "本轮工具调用已用完，请直接用已有信息回答"},
                                     ensure_ascii=False)})
                continue
            used += 1
            yield ("tool", {"id": call["id"], "phase": "start",
                            "name": call["name"], "arguments": call["arguments"]})
            got = box.run(call["name"], call["arguments"])
            yield ("tool", {"id": call["id"], "phase": "done", "name": call["name"],
                            "ok": got["ok"], "summary": got["summary"], "ms": got["ms"]})
            messages.append({"role": "tool", "tool_call_id": call["id"],
                             "content": got["text"]})

    # 走到步数上限还没答案：不再给工具，逼它用现有信息收尾
    for kind, piece in llm.chat_stream_events(messages):
        if kind == "delta":
            yield ("delta", piece)


@router.post("/chat")
def chat(payload: ChatIn, request: Request):
    body, ctx = _body(payload, request)
    reply = "".join(piece for kind, piece in _agent(body, _toolbox()) if kind == "delta")
    if not reply:
        raise HTTPException(status_code=503,
                            detail=llm.status().get("last_error") or "模型未配置或调用失败")
    return ok({"reply": reply, "model": llm.status()["model"],
               "chars": ctx["chars"], "sections": ctx["sections"]})


@router.post("/stream")
def stream(payload: ChatIn, request: Request):
    body, ctx = _body(payload, request)
    model = llm.status()["model"]

    def events():
        meta = {"model": model, "chars": ctx["chars"], "sections": ctx["sections"]}
        yield f"event: meta\ndata: {json.dumps(meta, ensure_ascii=False)}\n\n"

        # 上游偶发长时间不出字：排队、半开连接、或模型在中途卡住。这时如果服务端
        # 只是安静地等 socket，浏览器分不清「还在等」和「已经断了」，页面就是
        # 「回答到一半停住」——这正是用户看到的现象。整条链路（含工具调用）
        # 放到线程里跑，主生成器每 10 秒发一条 SSE 注释行保活。
        chunks: queue.Queue[tuple[str, object]] = queue.Queue()
        box = _toolbox()

        def pump() -> None:
            # 异常必须转成事件传出来：线程里的报错传不到请求上，只写半截就结束，
            # 前端看到的是「答完了」，与之前那个「卡住」是同一种误导。
            try:
                for kind, piece in _agent(body, box):
                    chunks.put((kind, piece))
            except Exception as exc:
                chunks.put(("fail", f"{type(exc).__name__}: {exc}"))
            else:
                chunks.put(("end", ""))

        threading.Thread(target=pump, daemon=True).start()
        started = time.monotonic()
        got = 0
        while True:
            try:
                kind, piece = chunks.get(timeout=HEARTBEAT)
            except queue.Empty:
                yield ": ping\n\n"
                continue
            if kind == "delta":
                got += len(piece)
                yield "data: " + json.dumps({"delta": piece}, ensure_ascii=False) + "\n\n"
                continue
            if kind == "tool":
                yield "event: tool\ndata: " + json.dumps(piece, ensure_ascii=False) + "\n\n"
                continue
            if kind == "fail":
                yield f"event: error\ndata: {json.dumps({'error': piece}, ensure_ascii=False)}\n\n"
                return
            break

        if got:
            payload_done = {"reply_chars": got,
                            "elapsed": round(time.monotonic() - started, 1)}
            yield f"event: done\ndata: {json.dumps(payload_done, ensure_ascii=False)}\n\n"
            return
        error = llm.status().get("last_error") or (
            "未配置模型：在 .env 里填 AF_LLM_BASE_URL 与 AF_LLM_API_KEY 后重启服务"
            if not llm.enabled() else "模型没有返回内容")
        yield f"event: error\ndata: {json.dumps({'error': error}, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
