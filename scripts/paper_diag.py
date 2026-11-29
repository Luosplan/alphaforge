"""Diagnose why daban/second paper accounts stay idle over catch-up window."""

from __future__ import annotations

import copy
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in ("packages/core", "packages/data", "packages/engine", "packages/api"):
    sys.path.insert(0, str(ROOT / p))


def main() -> int:
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_engine import paper, backtest as bt
    from alphaforge_api.deps import store

    reset_market()
    mkt = get_market()
    profile = store().profile()
    dates = [d.isoformat() for d in mkt.dates]
    window = dates[-50:]
    panel = bt.build_panel(mkt, days=max(120, len(window) + 40), max_codes=600)

    out: dict = {"window": [window[0], window[-1]], "strategies": {}}

    for sid in ("daban", "second", "dayvol", "trend"):
        spec = copy.deepcopy(STRATEGY_MAP[sid])
        pick_days = 0
        pick_n = 0
        veto_days = 0
        senti_tops: list[int] = []
        by_day = []
        for ds in window:
            sel = paper._selection_as_of(mkt, spec, ds, depth=8, panel=panel)
            items = sel.get("items") or []
            senti = sel.get("sentiment") or {}
            top = int(senti.get("top") or 0) if senti else 0
            senti_tops.append(top)
            note = ""
            min_top = float(spec.get("sent_min_top") or 0)
            if min_top and top < min_top:
                veto_days += 1
                note = f"sent_veto top={top}<{min_top:g}"
            elif items:
                pick_days += 1
                pick_n += len(items)
            by_day.append({
                "date": ds,
                "n": len(items),
                "top": top,
                "codes": [x.get("code") for x in items[:3]],
                "note": note,
            })

        # reset empty account + catch-up to see real fills
        paper.MAX_CATCHUP = 50
        acc = paper.empty_account(sid, spec.get("name") or sid, spec)
        acc["last_run"] = window[0]
        acc, info = paper.step(mkt, acc, profile)
        snap = paper.snapshot(mkt, acc)
        sum_ = snap.get("summary") or {}
        stats = snap.get("statistics") or {}
        exec_rows = acc.get("execution") or []
        skip_c: Counter[str] = Counter()
        for er in exec_rows:
            for sk in er.get("skips") or []:
                reason = sk.get("reason") or sk.get("label") or str(sk)
                skip_c[reason] += 1

        out["strategies"][sid] = {
            "pick_days": pick_days,
            "veto_days": veto_days,
            "avg_picks_when": round(pick_n / pick_days, 2) if pick_days else 0,
            "senti_top_max": max(senti_tops) if senti_tops else 0,
            "senti_top_ge6": sum(1 for t in senti_tops if t >= 6),
            "senti_top_ge5": sum(1 for t in senti_tops if t >= 5),
            "paper": {
                "nav": sum_.get("nav"),
                "pnl_pct": sum_.get("pnl_pct"),
                "closed": stats.get("closed_count"),
                "win_rate": stats.get("win_rate"),
                "positions": len(acc.get("positions") or []),
                "orders": len(acc.get("orders") or []),
                "equity_n": len(acc.get("equity") or []),
                "trades": len(acc.get("trades") or []),
                "last_run": acc.get("last_run"),
                "skip_reasons": dict(skip_c.most_common(12)),
                "dates": (info or {}).get("dates"),
            },
            "sample_days": [d for d in by_day if d["n"] or d["note"]][-12:],
        }
        print(
            f"{sid:8} pick_days={pick_days} veto={veto_days} "
            f"top>=6:{sum(1 for t in senti_tops if t >= 6)} "
            f"paper closed={stats.get('closed_count')} "
            f"nav={sum_.get('nav')} skips={dict(skip_c.most_common(5))}",
            flush=True,
        )

    path = ROOT / "data" / "paper_diag.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
