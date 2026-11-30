"""同花顺涨停分析：涨停名单、涨停原因、板块催化。

东财涨停池（`eastmoney.limit_up_pool`）只回答「谁涨停了、几连板」，回答不了
「为什么涨」。这里两条数据缺一不可：

- `limit_up_pool` —— 当日全部涨停股，每只带 `reason_type`（`算力租赁+数据中心
  +金融科技` 这种关键词串）。这是「炒什么」的原始素材：按关键词聚合出来的
  题材比「概念板块」准。概念板块是历史归类，一只算力票只要当年被贴过
  「比亚迪概念」，就永远出现在那个板块的涨停名单里，于是「比亚迪概念」的
  龙头变成了做 PCB 的。
- `block_top` —— 同一批股票按概念板块分组，附带 `reason_info`（行业催化 +
  公司原因长文）。**只取它的催化文本**，板块分组不参与任何判断。

接口不要 cookie，但要带 Referer，否则 403。两个响应各约 1MB，调用方必须缓存。
`filter=HS,GEM2STAR` 与官网默认一致：沪深主板 + 创业板 + 科创板，不含北交所。
"""

from __future__ import annotations

import datetime as dt
import re

from alphaforge_core.universe import exchange_of

from .base import fetch_json

BASE = "https://data.10jqka.com.cn/dataapi/limit_up"
_HEADERS = {"Referer": "https://data.10jqka.com.cn/"}
_ITEM = re.compile(r"^\d+[、.]\s*")
_BOARD = re.compile(r"(\d+)板")

_FIELDS = ("199112,10,9001,330323,330324,330325,9002,330329,"
           "133971,133970,1968584,3475914,9003,9004")

# 单页上限 200。极端行情一天能到 400+ 家（2026-11-27 是 413 家），必须翻页。
_PAGE = 200


def _num(raw: object) -> float:
    try:
        return float(raw)                            # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0


def _clock(ts: object) -> str:
    """封板时间戳 → `09:31`。上游给的是 Unix 秒，不是 `HHMMSS` 整数。"""
    try:
        return dt.datetime.fromtimestamp(int(ts)).strftime("%H:%M")  # type: ignore[arg-type]
    except (TypeError, ValueError, OSError):
        return ""


def _boards(raw: object) -> int:
    """`6天4板` → 4，`首板` → 1。

    取的是「板」前面的数字而不是天数：6 天里 4 个板是 4 天涨停，
    这个数决定它在题材里排第几把交椅。
    """
    txt = str(raw or "")
    hit = _BOARD.search(txt)
    return int(hit.group(1)) if hit else 1


def _reasons(text: object) -> list[str]:
    """抽「行业原因」条目。

    板块催化是公共的——同一板块里每只票那段完全一样，所以只取一只的；
    公司原因才是逐票的，不混进主线。
    """
    body = str(text or "")
    cut = body.find("行业原因")
    if cut < 0:
        return []
    seg = body[cut:].split("公司原因")[0].split("（免责声明")[0]
    out: list[str] = []
    for line in seg.splitlines():
        raw = line.strip()
        if not _ITEM.match(raw):
            continue
        item = _ITEM.sub("", raw).strip()
        if item:
            out.append(item)
    return out


def limit_up_pool(date: str) -> list[dict]:
    """当日全部涨停股。

    返回 `[{code, name, boards, high, change_pct, seal, first_seal, reason}]`。
    `seal` 是封单金额（元），`reason` 是 `reason_type` 原文，可能为空。
    """
    day = str(date).replace("-", "")
    out: list[dict] = []
    page = 1
    while page <= 5:                                 # 安全阀：一天 1000 家涨停不可能
        url = (f"{BASE}/limit_up_pool?page={page}&limit={_PAGE}&field={_FIELDS}"
               f"&filter=HS,GEM2STAR&order_field=330324&order_type=0&date={day}")
        doc = fetch_json(url, headers=_HEADERS, timeout=20.0)
        info = (doc.get("data") or {}).get("info") or []
        if not info:
            break
        for r in info:
            code = str(r.get("code") or "")
            if len(code) != 6:
                continue
            high = str(r.get("high_days") or "").strip()
            out.append({
                "code": f"{code}.{exchange_of(code)}",
                "name": str(r.get("name") or "").strip(),
                "boards": _boards(high),
                "high": high,
                "change_pct": round(_num(r.get("change_rate")), 2),
                "seal": _num(r.get("order_amount")),
                "first_seal": _clock(r.get("first_limit_up_time")),
                "reason": str(r.get("reason_type") or "").strip(),
            })
        if len(info) < _PAGE:
            break
        page += 1
    return out


def reason_texts(date: str) -> dict[str, list[str]]:
    """`{code6: [行业催化…]}`，code 不带交易所后缀。

    催化文本只在板块榜里，一个板块里所有票的那段相同，所以按 code 建索引后
    随便挑一只就是该题材的催化。
    """
    day = str(date).replace("-", "")
    doc = fetch_json(f"{BASE}/block_top?filter=HS&date={day}",
                     headers=_HEADERS, timeout=20.0)
    out: dict[str, list[str]] = {}
    for block in doc.get("data") or []:
        for s in block.get("stock_list") or []:
            code = str(s.get("code") or "")
            if len(code) == 6 and code not in out:
                out[code] = _reasons(s.get("reason_info"))
    return out
