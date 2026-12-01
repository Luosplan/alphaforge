"""龙虎榜知名游资 / 机柜名录。

东财只给营业部全称，不会标「陈小群」。这里用席位名子串对照表做标注；
内置常见机柜，用户标记写入仓库根 `data/lhb-traders.json`，覆盖同名匹配。
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]
_CUSTOM = Path(os.environ.get("AF_LHB_TRADERS") or (_ROOT / "data" / "lhb-traders.json"))
_lock = threading.Lock()
_cache: list[tuple[str, str]] | None = None

# (席位名子串, 游资名)；长串优先匹配，避免短词误伤
_BUILTIN: tuple[tuple[str, str], ...] = (
    ("国泰君安证券股份有限公司上海江苏路证券营业部", "赵老哥"),
    ("上海江苏路证券营业部", "赵老哥"),
    ("中信证券股份有限公司上海溧阳路证券营业部", "章盟主"),
    ("上海溧阳路证券营业部", "章盟主"),
    ("华泰证券股份有限公司深圳益田路荣超商务中心证券营业部", "炒股养家"),
    ("深圳益田路荣超商务中心证券营业部", "炒股养家"),
    ("华鑫证券有限责任公司上海茅台路证券营业部", "陈小群"),
    ("上海茅台路证券营业部", "陈小群"),
    ("华鑫证券上海分公司", "陈小群"),
    ("财通证券股份有限公司杭州上塘路证券营业部", "小鳄鱼"),
    ("杭州上塘路证券营业部", "小鳄鱼"),
    ("中国银河证券股份有限公司北京中关村大街证券营业部", "著名刺客"),
    ("北京中关村大街证券营业部", "著名刺客"),
    ("华鑫证券有限责任公司宁波桑田路证券营业部", "宁波桑田路"),
    ("宁波桑田路证券营业部", "宁波桑田路"),
    ("中信证券股份有限公司北京呼家楼证券营业部", "呼家楼"),
    ("北京呼家楼证券营业部", "呼家楼"),
    ("国泰君安证券股份有限公司南京太平南路证券营业部", "方新侠"),
    ("南京太平南路证券营业部", "方新侠"),
    ("华泰证券股份有限公司上海武定路证券营业部", "流沙河"),
    ("上海武定路证券营业部", "流沙河"),
    ("中信建投证券股份有限公司北京东城东直门南小街证券营业部", "玉如意"),
    ("东直门南小街证券营业部", "玉如意"),
    ("财通证券股份有限公司绍兴人民中路证券营业部", "低位挖掘"),
    ("绍兴人民中路证券营业部", "低位挖掘"),
    ("渤海证券股份有限公司天津金开道证券营业部", "金开道"),
    ("天津金开道证券营业部", "金开道"),
    ("东方财富证券股份有限公司拉萨东环路第一证券营业部", "拉萨天团"),
    ("东方财富证券股份有限公司拉萨团结路第二证券营业部", "拉萨天团"),
    ("拉萨东环路第一证券营业部", "拉萨天团"),
    ("拉萨团结路第二证券营业部", "拉萨天团"),
    ("国泰君安证券股份有限公司成都北一环路证券营业部", "成都帮主"),
    ("成都北一环路证券营业部", "成都帮主"),
    ("安信证券股份有限公司厦门思明南路证券营业部", "思明南路"),
    ("厦门思明南路证券营业部", "思明南路"),
    ("中信证券股份有限公司杭州延安路证券营业部", "杭州帮"),
    ("杭州延安路证券营业部", "杭州帮"),
)


def _custom_path() -> Path:
    return _CUSTOM


def _load_custom() -> list[tuple[str, str]]:
    path = _custom_path()
    if not path.is_file():
        return []
    doc = json.loads(path.read_text(encoding="utf-8"))
    rows = doc.get("entries") if isinstance(doc, dict) else doc
    out: list[tuple[str, str]] = []
    for r in rows or []:
        trader = str(r.get("trader") or "").strip()
        for m in r.get("match") or []:
            key = str(m).strip()
            if trader and key:
                out.append((key, trader))
        seat = str(r.get("seat_name") or "").strip()
        if trader and seat:
            out.append((seat, trader))
    return out


def _rules() -> list[tuple[str, str]]:
    global _cache
    with _lock:
        if _cache is None:
            custom = _load_custom()
            # 用户规则在前：同串覆盖内置
            merged: dict[str, str] = {}
            for key, trader in (*custom, *_BUILTIN):
                merged.setdefault(key, trader)
            _cache = sorted(merged.items(), key=lambda x: len(x[0]), reverse=True)
        return _cache


def invalidate() -> None:
    global _cache
    with _lock:
        _cache = None


def resolve(seat_name: str) -> str | None:
    name = (seat_name or "").strip()
    if not name:
        return None
    for key, trader in _rules():
        if key in name:
            return trader
    return None


def enrich_seat(seat: dict) -> dict:
    """给席位补 trader；命中游资且原类型是营业部时改 seat_type=游资。"""
    trader = resolve(seat.get("seat_name") or "")
    seat_type = seat.get("seat_type") or "营业部"
    if trader and seat_type == "营业部":
        seat_type = "游资"
    out = dict(seat)
    out["trader"] = trader
    out["seat_type"] = seat_type
    return out


def list_roster() -> dict:
    custom = _load_custom()
    builtin = list(_BUILTIN)
    traders = sorted({t for _, t in (*custom, *builtin)})
    return {
        "traders": traders,
        "builtin": [{"match": k, "trader": t} for k, t in builtin],
        "custom": [{"match": k, "trader": t} for k, t in custom],
    }


def mark(seat_name: str, trader: str) -> dict:
    """把席位记到用户名录；trader 空串则删除该席位的自定义标记。"""
    seat = (seat_name or "").strip()
    name = (trader or "").strip()
    if not seat:
        raise ValueError("seat_name 不能为空")

    path = _custom_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with _lock:
        doc: dict = {"entries": []}
        if path.is_file():
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                doc = raw
                doc.setdefault("entries", [])
            elif isinstance(raw, list):
                doc = {"entries": raw}

        entries: list[dict] = []
        for r in doc.get("entries") or []:
            matches = [str(m).strip() for m in (r.get("match") or []) if str(m).strip()]
            if r.get("seat_name"):
                matches.append(str(r["seat_name"]).strip())
            matches = [m for m in matches if m and m != seat]
            t = str(r.get("trader") or "").strip()
            if t and matches:
                entries.append({"trader": t, "match": matches})

        if name:
            entries.append({"trader": name, "match": [seat]})

        doc["entries"] = entries
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(path)

    invalidate()
    return {"seat_name": seat, "trader": name or None, "roster": list_roster()}
