"""策略经验库：每种策略一篇 md，记心得、复盘与参数变更的 WHY。

为什么单独成库，而不是继续塞进 playbook 结构化面板
----------------------------------------------
playbook 回答的是「今天这条策略怎么跑」；经验库回答的是「这条策略试过什么、
为什么亏、怎么改才更稳」。后者是连续文本——人要读、以后要 diff、改策略时
要对照，md 比临时拼出来的标签面板合适。
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from .selector import STRATEGIES

ROOT = Path(__file__).resolve().parents[3]
DOCS_DIR = Path(os.environ.get("AF_STRATEGY_DOCS_DIR") or (ROOT / "data" / "strategy-docs"))
if not DOCS_DIR.is_absolute():
    DOCS_DIR = ROOT / DOCS_DIR

_HEADING = re.compile(r"^#\s+(.+)$", re.M)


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
