"""策略经验库：每种策略一篇 md，记心得、复盘与参数变更的 WHY。

为什么单独成库，而不是继续塞进 playbook 结构化面板
----------------------------------------------
playbook 回答的是「今天这条策略怎么跑」；经验库回答的是「这条策略试过什么、
为什么亏、怎么改才更稳」。后者是连续文本——人要读、以后要 diff、改策略时
要对照，md 比临时拼出来的标签面板合适。
"""

from __future__ import annotations

import datetime as dt
import os
import re
from pathlib import Path

from .selector import STRATEGY_MAP, STRATEGIES

ROOT = Path(__file__).resolve().parents[3]
DOCS_DIR = Path(os.environ.get("AF_STRATEGY_DOCS_DIR") or (ROOT / "data" / "strategy-docs"))
if not DOCS_DIR.is_absolute():
    DOCS_DIR = ROOT / DOCS_DIR

_HEADING = re.compile(r"^#\s+(.+)$", re.M)
_DOC_ID = re.compile(r"^[a-zA-Z0-9_-]+$")
_REFLECT = "## 反思"


def _meta(text: str) -> tuple[str, str]:
    m = _HEADING.search(text)
    title = m.group(1).strip() if m else ""
    summary = ""
    after = text[m.end():] if m else text
    for line in after.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or s.startswith("---"):
            if summary:
                break
            continue
        if s.startswith(">"):
            s = s.lstrip("> ").strip()
        summary = s
        break
    return title, summary


def list_docs() -> list[dict]:
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    by_id = {}
    for path in DOCS_DIR.glob("*.md"):
        text = path.read_text(encoding="utf-8")
        title, summary = _meta(text)
        by_id[path.stem] = {
            "id": path.stem,
            "name": title or path.stem,
            "summary": summary,
        }
    ordered: list[dict] = []
    seen: set[str] = set()
    # 流程总览置顶：进知识库先看系统怎么串，再看各战法经验。
    if "flow" in by_id:
        ordered.append(by_id["flow"])
        seen.add("flow")
    for s in STRATEGIES:
        row = by_id.get(s["id"])
        if not row:
            continue
        if not row["name"] or row["name"] == s["id"]:
            row = {**row, "name": s["name"]}
        if not row["summary"]:
            row = {**row, "summary": s.get("desc") or ""}
        ordered.append(row)
        seen.add(s["id"])
    for sid, row in sorted(by_id.items()):
        if sid not in seen:
            ordered.append(row)
    return ordered


def read_doc(doc_id: str) -> str | None:
    path = DOCS_DIR / f"{doc_id}.md"
    if not path.is_file():
        return None
    return path.read_text(encoding="utf-8")


def append_note(doc_id: str, heading: str, body: str) -> dict:
    """把一条心得追加进对应策略 md 的「反思」小节。

    Lab「写入知识库」走这里：只追加、不重写整篇，避免把已有的选股/卖出说明冲掉。
    `flow` 是系统流程总览，禁止当策略经验写。
    """
    if not _DOC_ID.match(doc_id) or doc_id == "flow":
        raise ValueError(f"非法文档 id: {doc_id}")
    title = heading.strip()
    note = body.strip()
    if not title or not note:
        raise ValueError("标题与正文不能为空")

    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    path = DOCS_DIR / f"{doc_id}.md"
    today = dt.date.today().isoformat()
    block = f"\n### {title} · {today}\n\n{note}\n"

    if path.is_file():
        text = path.read_text(encoding="utf-8")
    else:
        name = (STRATEGY_MAP.get(doc_id) or {}).get("name") or doc_id
        text = (
            f"# {name}\n\n"
            f"> 由实验室写入的经验文档。\n\n"
            f"## 怎么提高收益率\n\n"
            f"## 怎么让回撤小\n\n"
            f"## 为啥会亏钱\n\n"
            f"{_REFLECT}\n"
        )

    idx = text.find(_REFLECT)
    if idx < 0:
        text = text.rstrip() + f"\n\n{_REFLECT}\n{block}"
    else:
        # 插在「反思」标题后、下一个同级标题前，保持其它小节不动
        start = idx + len(_REFLECT)
        nxt = re.search(r"\n##\s+", text[start:])
        insert_at = start + (nxt.start() if nxt else len(text) - start)
        text = text[:insert_at].rstrip() + "\n" + block + text[insert_at:]

    path.write_text(text, encoding="utf-8")
    return {"id": doc_id, "path": str(path.relative_to(ROOT)).replace("\\", "/")}
