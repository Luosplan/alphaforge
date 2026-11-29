"""Attribute daban/second paper losses under tradable sent gates."""

from __future__ import annotations

import copy
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in ("packages/core", "packages/data", "packages/engine", "packages/api"):
    sys.path.insert(0, str(ROOT / p))


def run_one(mkt, profile, sid: str, sent: int, start_last: str) -> dict:
    from alphaforge_engine import paper
    from alphaforge_engine.selector import STRATEGY_MAP

    paper.MAX_CATCHUP = 50
    spec = copy.deepcopy(STRATEGY_MAP[sid])
    spec["sent_min_top"] = sent
    acc = paper.empty_account(sid, spec.get("name") or sid, spec)
    acc["last_run"] = start_last
    acc, _ = paper.step(mkt, acc, profile)

    trades = acc.get("trades") or []
    closed = []
    open_buys: dict[str, dict] = {}
    for t in trades:
        side = (t.get("side") or "").lower()
        code = t.get("code")
        if side in ("buy", "b"):
            open_buys.setdefault(code, []).append(t)
        elif side in ("sell", "s", "trim"):
            buys = open_buys.get(code) or []
            buy = buys.pop(0) if buys else {}
            closed.append({
                "code": code,
                "name": t.get("name") or buy.get("name"),
                "buy_date": buy.get("date"),
                "sell_date": t.get("date"),
                "buy": buy.get("price"),
                "sell": t.get("price"),
                "shares": t.get("shares") or buy.get("shares"),
                "pnl": t.get("pnl"),
                "pnl_pct": t.get("pnl_pct"),
                "reason": t.get("reason") or t.get("note") or t.get("action"),
                "held": t.get("held_days"),
            })

    reasons = Counter(str(c.get("reason") or "?") for c in closed)
    skips: Counter[str] = Counter()
    for er in acc.get("execution") or []:
        for sk in er.get("skips") or []:
            skips[str(sk.get("reason") or sk.get("label") or sk)] += 1

    snap = paper.snapshot(mkt, acc)
    return {
        "sent": sent,
        "summary": snap.get("summary"),
        "statistics": snap.get("statistics"),
        "closed": closed,
        "exit_reasons": dict(reasons),
        "skips": dict(skips.most_common(15)),
        "open_positions": [
            {"code": p.get("code"), "name": p.get("name"), "cost": p.get("cost"),
             "shares": p.get("shares"), "opened": p.get("opened") or p.get("buy_date")}
            for p in (acc.get("positions") or [])
        ],
        "pending_orders": [
            {"code": o.get("code"), "side": o.get("side"), "ref": o.get("ref_price") or o.get("price")}
            for o in (acc.get("orders") or [])
        ],
    }


def main() -> int:
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_api.deps import store

    reset_market()
    mkt = get_market()
    profile = store().profile()
    dates = [d.isoformat() for d in mkt.dates]
    start_last = dates[max(0, len(dates) - 46)]

    out = {"start_last": start_last, "runs": {}}
    for sid in ("daban", "second"):
        for sent in (3, 2):
            key = f"{sid}_sent{sent}"
            print(f"=== {key} ===", flush=True)
            row = run_one(mkt, profile, sid, sent, start_last)
            out["runs"][key] = row
            stats = row.get("statistics") or {}
            print(
                f"  closed={stats.get('closed_count')} wr={stats.get('win_rate')} "
                f"exits={row['exit_reasons']} skips={row['skips']}",
                flush=True,
            )
            for c in row["closed"]:
                print(
                    f"  {c['buy_date']}->{c['sell_date']} {c['code']} "
                    f"pnl={c['pnl']} pct={c['pnl_pct']} reason={c['reason']}",
                    flush=True,
                )

    path = ROOT / "data" / "paper_loss_attr.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
