"""策略经验库：按策略一篇 md；支持实验室追加心得。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from alphaforge_engine import strategy_docs

from ..deps import ok

router = APIRouter(prefix="/strategy-docs", tags=["strategy-docs"])


class AppendIn(BaseModel):
    heading: str = Field(min_length=1, max_length=120)
    body: str = Field(min_length=1, max_length=50_000)


@router.get("")
def index(request: Request):
    return ok({"items": strategy_docs.list_docs()})


@router.get("/{doc_id}")
def doc(request: Request, doc_id: str):
    text = strategy_docs.read_doc(doc_id)
    if text is None:
        raise HTTPException(status_code=404, detail=f"{doc_id} 还没有经验文档")
    return ok({"id": doc_id, "markdown": text})


@router.post("/{doc_id}/append")
def append(doc_id: str, payload: AppendIn, request: Request):
    try:
        got = strategy_docs.append_note(doc_id, payload.heading, payload.body)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ok(got)
