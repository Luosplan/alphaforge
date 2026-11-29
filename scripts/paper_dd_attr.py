"""Find which trades drive paper max-drawdown for each strategy."""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in ("packages/core", "packages/data", "packages/engine", "packages/api"):
    sys.path.insert(0, str(ROOT / p))


def run(mkt, profile, sid: str, start_last: str) -> dict:
    from alphaforge_engine import paper
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_core.metrics import max_drawdown as _mdd

    paper.MAX_CATCHUP = 90
    spec = copy.deepcopy(STRATEGY_MAP[sid])
    acc = paper.empty_account(sid, spec.get("name") or sid, spec)
    acc["last_run"] = start_last
    acc, _ = paper.step(mkt, acc, profile)
    eq_rows = acc.get("equity") or []
    values = [float(r["value"]) for r in eq_rows if r.get("value") is not None]
    dd, peak_i, trough_i = _mdd(values) if len(values) >= 2 else (0.0, 0, 0)
    peak_date = eq_rows[peak_i]["date"] if eq_rows else None
    trough_date = eq_rows[trough_i]["date"] if eq_rows else None

    trades = acc.get("trades") or []
    closed = []
    buys: dict[str, list] = {}
    for t in trades:
        side = (t.get("side") or "").lower()
        code = t.get("code")
        if side in ("buy", "b"):
            buys.setdefault(code, []).append(t)
        elif side in ("sell", "s", "trim"):
            bl = buys.get(code) or []
            buy = bl.pop(0) if bl else {}
            closed.append({
                "code": code,
                "name": t.get("name") or buy.get("name"),
                "buy_date": buy.get("date"),
                "sell_date": t.get("date"),
                "pnl": t.get("pnl"),
                "pnl_pct": t.get("pnl_pct"),
                "reason": t.get("reason"),
            })

    # trades overlapping drawdown window
    in_dd = [
        c for c in closed
        if c.get("sell_date") and peak_date and trough_date
        and peak_date <= str(c["sell_date"]) <= trough_date
    ]
    in_dd.sort(key=lambda c: float(c.get("pnl") or 0))
    snap = paper.snapshot(mkt, acc)
    return {
        "summary": snap.get("summary"),
        "statistics": snap.get("statistics"),
        "dd": dd,
        "peak_date": peak_date,
        "trough_date": trough_date,
        "worst_in_dd": in_dd[:8],
        "all_losers": sorted(
            [c for c in closed if float(c.get("pnl") or 0) < 0],
            key=lambda c: float(c.get("pnl") or 0),
        )[:8],
    }


def main() -> int:
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_api.deps import store

    reset_market()
    mkt = get_market()
    profile = store().profile()
    dates = [d.isoformat() for d in mkt.dates]
    start = dates[max(0, len(dates) - 80)]
    out = {"start_last": start, "strategies": {}}
    for sid in ("daban", "second", "dayvol", "trend"):
        row = run(mkt, profile, sid, start)
        out["strategies"][sid] = row
        print(
            f"=== {sid} dd={row['dd']*100:.1f}% peak={row['peak_date']} "
            f"trough={row['trough_date']} wr={(row.get('statistics') or {}).get('win_rate')} "
            f"pnl={(row.get('summary') or {}).get('pnl_pct')} ===",
            flush=True,
        )
        for c in row["worst_in_dd"]:
            print(
                f"  DD {c['buy_date']}->{c['sell_date']} {c['code']} "
                f"pnl={c['pnl']} pct={c['pnl_pct']} {c['reason']}",
                flush=True,
            )
        if not row["worst_in_dd"]:
            for c in row["all_losers"][:5]:
                print(
                    f"  LOSS {c['buy_date']}->{c['sell_date']} {c['code']} "
                    f"pnl={c['pnl']} pct={c['pnl_pct']} {c['reason']}",
                    flush=True,
                )
    path = ROOT / "data" / "paper_dd_attr.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
