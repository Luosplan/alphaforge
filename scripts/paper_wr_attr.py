"""Paper loss attribution for all strategies — feed win-rate fixes."""

from __future__ import annotations

import copy
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in ("packages/core", "packages/data", "packages/engine", "packages/api"):
    sys.path.insert(0, str(ROOT / p))


def run(mkt, profile, sid: str, start_last: str) -> dict:
    from alphaforge_engine import paper
    from alphaforge_engine.selector import STRATEGY_MAP

    paper.MAX_CATCHUP = 50
    spec = copy.deepcopy(STRATEGY_MAP[sid])
    acc = paper.empty_account(sid, spec.get("name") or sid, spec)
    acc["last_run"] = start_last
    acc, _ = paper.step(mkt, acc, profile)
    snap = paper.snapshot(mkt, acc)
    trades = acc.get("trades") or []

    buys: dict[str, list] = {}
    closed = []
    for t in trades:
        side = (t.get("side") or "").lower()
        code = t.get("code")
        if side in ("buy", "b"):
            buys.setdefault(code, []).append(t)
        elif side in ("sell", "s", "trim"):
            bl = buys.get(code) or []
            buy = bl.pop(0) if bl else {}
            pnl = t.get("pnl")
            pct = t.get("pnl_pct")
            closed.append({
                "code": code,
                "name": t.get("name") or buy.get("name"),
                "buy_date": buy.get("date"),
                "sell_date": t.get("date"),
                "buy": buy.get("price"),
                "sell": t.get("price"),
                "pnl": pnl,
                "pnl_pct": pct,
                "reason": t.get("reason") or t.get("note"),
                "held": t.get("held_days"),
                "win": (pct is not None and float(pct) > 0) or (pnl is not None and float(pnl) > 0),
            })

    by_reason = Counter(str(c.get("reason") or "?") for c in closed)
    lose_reason = Counter(str(c.get("reason") or "?") for c in closed if not c["win"])
    win_reason = Counter(str(c.get("reason") or "?") for c in closed if c["win"])
    skips: Counter[str] = Counter()
    for er in acc.get("execution") or []:
        for sk in er.get("skips") or []:
            skips[str(sk.get("reason") or sk.get("label") or sk)] += 1

    return {
        "spec": {
            "sent_min_top": spec.get("sent_min_top"),
            "time_stop": spec.get("time_stop"),
            "stop_atr": spec.get("stop_atr"),
            "tp1_atr": spec.get("tp1_atr"),
            "tp2_atr": spec.get("tp2_atr"),
            "gap_band": spec.get("gap_band"),
            "gap_gate": spec.get("gap_gate"),
            "top_n": spec.get("top_n"),
        },
        "summary": snap.get("summary"),
        "statistics": snap.get("statistics"),
        "closed": closed,
        "by_reason": dict(by_reason),
        "lose_reason": dict(lose_reason),
        "win_reason": dict(win_reason),
        "skips": dict(skips.most_common(12)),
        "losers": [c for c in closed if not c["win"]],
        "winners": [c for c in closed if c["win"]],
    }


def main() -> int:
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_api.deps import store

    reset_market()
    mkt = get_market()
    profile = store().profile()
    dates = [d.isoformat() for d in mkt.dates]
    start_last = dates[max(0, len(dates) - 46)]

    out = {"start_last": start_last, "strategies": {}}
    for sid in ("daban", "second", "dayvol", "trend"):
        print(f"=== {sid} ===", flush=True)
        row = run(mkt, profile, sid, start_last)
        out["strategies"][sid] = row
        st = row.get("statistics") or {}
        print(
            f"  wr={st.get('win_rate')} closed={st.get('closed_count')} "
            f"pnl={(row.get('summary') or {}).get('pnl_pct')} "
            f"lose_exits={row['lose_reason']} win_exits={row['win_reason']}",
            flush=True,
        )
        for c in row["losers"][:8]:
            print(
                f"  LOSE {c['buy_date']}->{c['sell_date']} {c['code']} "
                f"pct={c['pnl_pct']} {c['reason']}",
                flush=True,
            )

    path = ROOT / "data" / "paper_wr_attr.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
