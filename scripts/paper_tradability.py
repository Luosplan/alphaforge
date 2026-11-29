"""Diagnose board strategies' paper tradability; compare sent gates; run paper catch-up."""

from __future__ import annotations

import copy
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in ("packages/core", "packages/data", "packages/engine", "packages/api"):
    sys.path.insert(0, str(ROOT / p))


def _gap_pct(panel, d: int, ci: int) -> float | None:
    bars = panel.bars[ci]
    # bars["c"] / bars["o"] aligned with panel.bar pointer
    p0 = panel.bar[d][ci]
    p1 = panel.bar[d + 1][ci] if d + 1 < len(panel.dates) else -1
    if p0 < 0 or p1 < 0:
        return None
    c0 = float(bars["c"][p0])
    o1 = float(bars["o"][p1])
    if c0 <= 0 or o1 <= 0:
        return None
    return (o1 / c0 - 1.0) * 100.0


def main() -> int:
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine.selector import STRATEGY_MAP, normalize_spec
    from alphaforge_engine import backtest as bt, harness, paper
    from alphaforge_api.lab_store import get_lab
    from alphaforge_api.deps import store

    t0 = time.monotonic()
    reset_market()
    mkt = get_market()
    profile = store().profile()
    panel = bt.build_panel(mkt, days=120, max_codes=600)

    gap_report: dict = {}
    for sid in ("daban", "second"):
        spec = normalize_spec(STRATEGY_MAP[sid], 8)
        weights = {k: v for k, v in (spec["weights"] or {}).items() if k in panel.z}
        tot = sum(weights.values()) or 1.0
        weights = {k: v / tot for k, v in weights.items()}
        band = list(spec.get("gap_band") or [0.5, 7])
        rows = []
        for sent in (6, 4, 3):
            cfg = {
                "top_n": 3,
                "max_per_industry": spec["max_per_industry"],
                "pool_limit_min": spec["pool_limit_min"],
                "pool_limit_max": spec["pool_limit_max"],
                "board_tiers": spec["board_tiers"],
                "sent_min_top": sent,
                "filters": spec["filters"],
            }
            orders = fills = 0
            details = []
            start = max(0, len(panel.dates) - 50)
            for d in range(start, len(panel.dates) - 1):
                picks = bt._select(panel, d, weights, cfg, 3)
                if not picks:
                    continue
                senti = panel.senti[d] if panel.senti else {}
                for ci, score in picks[:3]:
                    orders += 1
                    gap = _gap_pct(panel, d, ci)
                    ok = gap is not None and band[0] <= gap <= band[1]
                    if ok:
                        fills += 1
                    details.append({
                        "sig": panel.dates[d],
                        "fill_day": panel.dates[d + 1],
                        "code": panel.codes[ci],
                        "gap": None if gap is None else round(gap, 2),
                        "ok": ok,
                        "sent": senti,
                        "score": round(float(score), 4),
                    })
            rows.append({
                "sent": sent,
                "orders": orders,
                "fills": fills,
                "fill_rate": None if not orders else round(fills / orders * 100, 1),
                "details": details,
            })
            print(
                f"{sid} sent>={sent}: orders={orders} fills={fills} "
                f"rate={rows[-1]['fill_rate']}% sample={details[:4]}",
                flush=True,
            )
        gap_report[sid] = {"band": band, "by_sent": rows}

    print("\n=== backtest sent sensitivity ===", flush=True)
    bt_rows: dict = {}
    for sid in ("daban", "second"):
        bt_rows[sid] = {}
        base = copy.deepcopy(STRATEGY_MAP[sid])
        for sent in (6, 4, 3):
            spec = copy.deepcopy(base)
            spec["sent_min_top"] = sent
            bt_rows[sid][sent] = {}
            for days in (750, 250):
                m = bt.run_backtest(
                    mkt, spec, days=days, max_codes=600,
                    capital=1_000_000.0, profile=profile,
                )["metrics"]
                row = {
                    "ret": float(m["total_return"]),
                    "wr": float(m["win_rate"]),
                    "dd": float(m["max_drawdown"]),
                    "n": m["closed_count"],
                    "ann": m.get("annual_return"),
                    "cal": m.get("calmar"),
                }
                bt_rows[sid][sent][days] = row
                print(
                    f"{sid} sent{sent} d{days} ret={row['ret']:.4f} "
                    f"wr={row['wr']:.1f} dd={row['dd']:.4f} n={row['n']}",
                    flush=True,
                )

    # Choose tradable sent: prefer more paper fills in cold market without
    # destroying 250d (live-relevant) too badly. Decision logged below.
    # Rule for live-ready: paper must actually select→buy→sell.
    chosen: dict[str, int] = {}
    for sid in ("daban", "second"):
        base6 = bt_rows[sid][6]
        pick = 6
        for sent in (4, 3):
            m750 = bt_rows[sid][sent][750]
            m250 = bt_rows[sid][sent][250]
            # allow if 250 not much worse and paper fill days rise
            gap_fills = next(
                r["fills"] for r in gap_report[sid]["by_sent"] if r["sent"] == sent
            )
            base_fills = next(
                r["fills"] for r in gap_report[sid]["by_sent"] if r["sent"] == 6
            )
            if gap_fills <= base_fills:
                continue
            # 250: ret drop < 8pp absolute, wr drop < 8pp, dd not worse by >3pp
            dret = m250["ret"] - base6[250]["ret"]
            dwr = m250["wr"] - base6[250]["wr"]
            ddd = m250["dd"] - base6[250]["dd"]
            if dret < -0.08 or dwr < -8 or ddd < -0.03:
                print(f"  skip {sid} sent{sent}: 250 damage dret={dret:+.3f} dwr={dwr:+.1f} ddd={ddd:+.3f}", flush=True)
                continue
            pick = sent
            print(
                f"  candid {sid} sent{sent}: fills {base_fills}->{gap_fills} "
                f"250 dret={dret:+.3f} dwr={dwr:+.1f} ddd={ddd:+.3f}",
                flush=True,
            )
        chosen[sid] = pick
        print(f"CHOSEN {sid} sent_min_top={pick}", flush=True)

    # Apply chosen sent into STRATEGY_MAP via return plan; caller patches selector.
    # Run paper catch-up with patched specs in-memory first.
    print("\n=== paper catch-up 50d with chosen sent ===", flush=True)
    paper.MAX_CATCHUP = 50
    lab = get_lab()
    dates = list(mkt.dates)
    start_last = dates[max(0, len(dates) - 51)].isoformat()
    paper_out: dict = {}
    for sid in ("daban", "second", "dayvol", "trend"):
        spec = copy.deepcopy(STRATEGY_MAP[sid])
        if sid in chosen:
            spec["sent_min_top"] = chosen[sid]
        acc = paper.empty_account(sid, spec.get("name") or sid, spec)
        acc["last_run"] = start_last
        acc, info = paper.step(mkt, acc, profile)
        lab.put_account(acc)
        snap = paper.snapshot(mkt, acc)
        sum_ = snap.get("summary") or {}
        stats = snap.get("statistics") or {}
        gv = harness.graduate_verdict(snap)
        exec_rows = acc.get("execution") or []
        fills = sum(int(e.get("filled_count") or 0) for e in exec_rows if isinstance(e, dict))
        orders = sum(int(e.get("order_count") or e.get("orders") or 0) for e in exec_rows if isinstance(e, dict))
        paper_out[sid] = {
            "sent": spec.get("sent_min_top"),
            "nav": sum_.get("nav"),
            "pnl_pct": sum_.get("pnl_pct"),
            "positions": len(acc.get("positions") or []),
            "orders_pending": len(acc.get("orders") or []),
            "closed": int(stats.get("closed_count") or len(acc.get("trades") or [])),
            "win_rate": stats.get("win_rate"),
            "equity_n": len(acc.get("equity") or []),
            "exec_orders": orders,
            "exec_fills": fills,
            "last_run": acc.get("last_run"),
            "graduation": {
                "ready": gv.get("ready"),
                "action": gv.get("action"),
                "reason": gv.get("reason"),
            },
            "catchup_dates": (info or {}).get("dates"),
            "log_tail": (acc.get("log") or [])[-8:],
        }
        print(
            f"{sid:8} sent={spec.get('sent_min_top')} nav={paper_out[sid]['nav']} "
            f"pnl={paper_out[sid]['pnl_pct']} closed={paper_out[sid]['closed']} "
            f"wr={paper_out[sid]['win_rate']} pos={paper_out[sid]['positions']} "
            f"grad={gv.get('action')} log={paper_out[sid]['log_tail'][:2]}",
            flush=True,
        )

    out = {
        "chosen_sent": chosen,
        "gap_report": {
            sid: {
                "band": gap_report[sid]["band"],
                "by_sent": [
                    {k: v for k, v in r.items() if k != "details"}
                    for r in gap_report[sid]["by_sent"]
                ],
            }
            for sid in gap_report
        },
        "backtest": bt_rows,
        "paper": paper_out,
        "elapsed_sec": round(time.monotonic() - t0, 1),
    }
    path = ROOT / "data" / "paper_tradability.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"\nwrote {path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
