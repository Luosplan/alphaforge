"""策略经验库：按策略一篇 md，只读。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from alphaforge_engine import strategy_docs

from ..deps import ok

router = APIRouter(prefix="/strategy-docs", tags=["strategy-docs"])


@router.get("")
def index(request: Request):
    return ok({"items": strategy_docs.list_docs()})


@router.get("/{doc_id}")
def doc(request: Request, doc_id: str):
    text = strategy_docs.read_doc(doc_id)
    if text is None:
        raise HTTPException(status_code=404, detail=f"{doc_id} 还没有经验文档")
    return ok({"id": doc_id, "markdown": text})
