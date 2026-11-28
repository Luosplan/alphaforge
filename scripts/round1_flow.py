"""四策略第一轮完整流程：因子同步 → 基线回测 → 模拟盘重置推进 → 进化 → 复盘写库。"""

from __future__ import annotations

import json
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in ("packages/core", "packages/data", "packages/engine", "packages/api"):
    sys.path.insert(0, str(ROOT / p))

STRATEGIES = ("daban", "second", "trend", "dayvol")


def _log(msg: str) -> None:
    print(msg, flush=True)


def main() -> int:
    t0 = time.monotonic()
    summary: dict = {"steps": [], "strategies": {}}

    from alphaforge_data.sync import Syncer
    from alphaforge_data.db import connect, get_meta, table_counts
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine import backtest as bt
    from alphaforge_engine import harness, paper, journal
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_api.lab_store import get_lab
    from alphaforge_api.deps import store
    from alphaforge_api.routers import lab as lab_router

    # ---- 1. 因子同步（amp5 新列）
    _log("=== 1/5 同步因子 ===")
    reset_market()
    mkt = get_market()
    syncer = Syncer(mkt.repo, workers=24)
    n = syncer.step_factor()
    conn = mkt.repo.conn
    amp5_n = 0
    try:
        amp5_n = conn.execute(
            "SELECT COUNT(*) FROM factor WHERE amp5 IS NOT NULL AND amp5 > 0"
        ).fetchone()[0]
    except Exception as exc:  # noqa: BLE001
        _log(f"  amp5 查询失败: {exc}")
    summary["steps"].append({
        "step": "factor_sync", "rows": n, "amp5_nonzero": amp5_n,
        "trade_date": get_meta(conn, "trade_date"),
        "counts": dict(table_counts(conn)),
    })
    _log(f"  factor rows={n}, amp5>0={amp5_n}, trade={get_meta(conn, 'trade_date')}")

    reset_market()
    mkt = get_market()
    profile = store().profile()
    lab = get_lab()

    # 旧账户 params.time_stop 会被 clamp 到新声明邻域下界（如 3→5），
    # 回测前必须按 STRATEGY_MAP 重建空户，否则改参不生效。
    _log("=== 1b/5 按最新策略重置账户 ===")
    for sid in STRATEGIES:
        spec = dict(STRATEGY_MAP[sid])
        acc = paper.empty_account(sid, spec.get("name") or sid, spec)
        lab.put_account(acc)
        _log(f"  reset {sid} time_stop={spec.get('time_stop')}")

    # ---- 2. 基线回测
    _log("=== 2/5 基线回测（750 天 / 600 只）===")
    for sid in STRATEGIES:
        spec = lab_router._live_spec(sid)
        _log(f"  backtest {sid} ({spec.get('name')}) …")
        t1 = time.monotonic()
        try:
            report = bt.run_backtest(
                mkt, spec, days=750, capital=1_000_000.0,
                params=lab_router._live_params(sid),
                profile=profile,
            )
            lab.put_backtest(sid, report)
            m = report.get("metrics") or {}
            row = {
                "ok": True,
                "elapsed": round(time.monotonic() - t1, 1),
                "total_return": m.get("total_return"),
                "annual_return": m.get("annual_return"),
                "max_drawdown": m.get("max_drawdown"),
                "win_rate": m.get("win_rate"),
                "trades": m.get("trades") or m.get("closed_trades"),
                "calmar": m.get("calmar"),
            }
            _log(
                f"    ret={row['total_return']} ann={row['annual_return']} "
                f"dd={row['max_drawdown']} wr={row['win_rate']} "
                f"n={row['trades']} ({row['elapsed']}s)"
            )
        except Exception as exc:  # noqa: BLE001
            row = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
            _log(f"    FAIL {row['error']}")
            traceback.print_exc()
        summary["strategies"].setdefault(sid, {})["backtest"] = row

    # ---- 3. 模拟盘重置 + 推进
    _log("=== 3/5 模拟盘重置并推进 ===")
    reset_market()
    mkt = get_market()
    for sid in STRATEGIES:
        spec = lab_router._live_spec(sid)
        acc = paper.empty_account(sid, spec.get("name") or sid, spec)
        lab.put_account(acc)
        acc, info = paper.step(mkt, acc, profile)
        lab.put_account(acc)
        snap = paper.snapshot(mkt, acc)
        sum_ = snap.get("summary") or {}
        row = {
            "date": info.get("date") or sum_.get("as_of"),
            "nav": sum_.get("nav"),
            "cash": sum_.get("cash"),
            "positions": len(snap.get("positions") or []),
            "orders": len(acc.get("orders") or []),
            "plans": len(snap.get("plans") or []),
            "advanced": info.get("advanced"),
            "skipped": info.get("skipped") or info.get("reason"),
        }
        summary["strategies"].setdefault(sid, {})["paper"] = row
        _log(
            f"  {sid}: nav={row['nav']} pos={row['positions']} "
            f"orders={row['orders']} plans={row['plans']} date={row['date']}"
        )

    # ---- 4. 第一轮进化（收盘同款：24×6 / 60 天）
    _log("=== 4/5 第一轮进化 ===")
    for sid in STRATEGIES:
        _log(f"  evolve {sid} …")
        t1 = time.monotonic()
        try:
            got = lab_router.run_evolve_blocking(sid, apply=True)
            got["elapsed"] = round(time.monotonic() - t1, 1)
            summary["strategies"].setdefault(sid, {})["evolve"] = got
            _log(
                f"    action={got.get('action')} applied={got.get('applied')} "
                f"edge={got.get('edge')} reason={got.get('reason')} "
                f"({got['elapsed']}s)"
            )
        except Exception as exc:  # noqa: BLE001
            row = {"ok": False, "error": f"{type(exc).__name__}: {exc}",
                   "elapsed": round(time.monotonic() - t1, 1)}
            summary["strategies"].setdefault(sid, {})["evolve"] = row
            _log(f"    FAIL {row['error']}")
            traceback.print_exc()

    # ---- 5. 复盘写库 + 毕业判定
    _log("=== 5/5 复盘写库 + 毕业判定 ===")
    reset_market()
    mkt = get_market()
    today = mkt.trade_date.isoformat() if mkt.trade_date else None
    alive = {}
    for sid in STRATEGIES:
        acc = lab.account(sid)
        if acc:
            alive[sid] = acc
    try:
        if today and alive:
            doc = journal.write_day(mkt, today, alive)
            journal.write_lessons(alive)
            synced = journal.sync_strategy_docs(today, alive)
            summary["journal"] = {
                "file": doc.get("file"), "stats": doc.get("stats"),
                "strategy_docs": [r["id"] for r in synced],
            }
            _log(f"  journal {doc.get('file')} docs={summary['journal']['strategy_docs']}")
        else:
            summary["journal"] = {"skipped": "no trade_date or accounts"}
            _log("  journal skipped")
    except Exception as exc:  # noqa: BLE001
        summary["journal"] = {"error": f"{type(exc).__name__}: {exc}"}
        _log(f"  journal FAIL {summary['journal']['error']}")
        traceback.print_exc()

    for sid in STRATEGIES:
        acc = lab.account(sid) or {}
        snap = paper.snapshot(mkt, acc) if acc else None
        gv = harness.graduate_verdict(snap)
        summary["strategies"].setdefault(sid, {})["graduation"] = {
            "ready": gv.get("ready"),
            "action": gv.get("action"),
            "reason": gv.get("reason"),
        }
        _log(f"  graduate {sid}: {gv.get('action')} — {gv.get('reason')}")

    summary["elapsed_sec"] = round(time.monotonic() - t0, 1)
    out = ROOT / "data" / "round2_summary.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    _log(f"=== 完成 {summary['elapsed_sec']}s → {out} ===")
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
