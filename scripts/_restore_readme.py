"""Restore wiped README.md from Cursor local history and inject flow blurb."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = Path.home() / "AppData/Roaming/Cursor/User/History/-45718a08/7iF1.md"
DST = ROOT / "README.md"

BLURB = (
    "默认**全程模拟、稳定才实盘**：回测定基线 → AI/遗传搜索改参 → 模拟盘用真行情逐日\n"
    "选股并模拟买卖 → 复盘写入知识库再优化。胜率、收益、回撤与执行质量同时稳住才谈实盘；\n"
    "实盘样本再回流验证。完整闭环与毕业门槛见 `data/strategy-docs/flow.md`。\n\n"
)
ANCHOR = "三块内容共用一份「回测面板」"


def main() -> None:
    text = SRC.read_text(encoding="utf-8")
    # Drop accidental trailing base64 blob if present
    cut = text.find("\n![](data:image")
    if cut > 0:
        text = text[:cut].rstrip() + "\n"
    if BLURB.strip() not in text and ANCHOR in text:
        text = text.replace(ANCHOR, BLURB + ANCHOR, 1)
    DST.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {DST} ({len(text.splitlines())} lines)")


if __name__ == "__main__":
    main()
