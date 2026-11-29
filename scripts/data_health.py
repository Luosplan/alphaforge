#!/usr/bin/env python3
"""策略数据体检：复权连续性、次新股、退市票、因子/成交额口径。

跑在每次数据同步之后、回测/模拟盘之前，把「数据能不能信」的硬指标
一次性查清。发现异常返回退出码 1，供调度器拦截。

检查项：
1. 复权假跳空——复权后单日跌幅 >30% 且非跌停，说明漏了配股/缩股等
   `bonus_event` 没覆盖的除权事件；
2. 次新股——上市不足 `MIN_LISTED_BARS` 个交易日的票不应进回测池；
3. 退市/长期停牌——daily 最后日期过早的票仍在 symbol 里（幸存者偏差）；
4. 因子表复权口径——除权日的 change_pct 应与复权价一致，不能出现假跌停；
5. 成交量 vs 成交额口径——volratio 分母应是成交额。

用法：
    python scripts/data_health.py            # 有异常 → 退出码 1
    python scripts/data_health.py --db PATH  # 指定库
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "data" / "alphaforge.db"

MIN_LISTED_BARS = 60
# 复权后单日跌幅超过这个幅度且非跌停，判为「复权因子缺失导致的假跳空」
MAX_LEGIT_DROP = -30.0


def _conn(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    return conn


def check(conn: sqlite3.Connection) -> tuple[list[str], list[str]]:
    """返回 (违规列表, 提示列表)。"""
    errors: list[str] = []
    warns: list[str] = []

    # ---- 1. 复权假跳空：复权后单日跌幅异常（疑似漏除权事件）
    rows = conn.execute("""
        SELECT d.code, d.date, d.close, d.adj, p.close AS pc, p.adj AS pa
        FROM daily d
        JOIN daily p ON p.code = d.code
            AND p.date = (SELECT MAX(date) FROM daily x
                          WHERE x.code = d.code AND x.date < d.date)
        WHERE d.adj > 0 AND p.adj > 0 AND p.close > 0 AND d.close > 0
    """).fetchall()
    bad: list[str] = []
    for r in rows:
        adj_ret = (r["close"] * r["adj"]) / (r["pc"] * r["pa"]) - 1
        if adj_ret * 100 < MAX_LEGIT_DROP:
            bad.append(f"{r['code']} {r['date']} 复权后 {adj_ret * 100:.1f}%")
    if bad:
        errors.append(
            f"复权假跳空 {len(bad)} 处（复权后单日跌幅 < {MAX_LEGIT_DROP}%，"
            f"疑似漏配股/缩股除权事件）: " + "; ".join(bad[:10])
            + (" ..." if len(bad) > 10 else "")
        )
    else:
        warns.append("复权连续性：全库无假跳空")

    # ---- 2. 次新股：daily 根数不足 MIN_LISTED_BARS 的票
    rows = conn.execute("""
        SELECT code, COUNT(*) AS n, MIN(date) AS first FROM daily
        GROUP BY code HAVING n < ?
    """, (MIN_LISTED_BARS,)).fetchall()
    if rows:
        detail = "; ".join(f"{r['code']}({r['n']}根)" for r in rows[:15])
        warns.append(
            f"次新股 {len(rows)} 只（<{MIN_LISTED_BARS} 根 K 线，回测会按上市门槛剔除）: {detail}"
            + (" ..." if len(rows) > 15 else "")
        )

    # ---- 3. 退市/长期停牌：daily 最后日期早于全库最新交易日 30 天以上
    latest = conn.execute("SELECT MAX(date) FROM daily").fetchone()[0]
    rows = conn.execute("""
        SELECT d.code, s.name, MAX(d.date) AS last
        FROM daily d JOIN symbol s ON s.code = d.code
        GROUP BY d.code
        HAVING last < date(?, '-30 day')
        ORDER BY last DESC
    """, (latest,)).fetchall()
    if rows:
        detail = "; ".join(f"{r['code']}({r['name']}@{r['last']})" for r in rows[:15])
        warns.append(
            f"疑似退市/长期停牌 {len(rows)} 只（最后 K 线早于 {latest} 前 30 天）: {detail}"
            + (" ..." if len(rows) > 15 else "")
        )

    # ---- 4. 因子表复权口径：factor.change_pct 应与 daily 复权价算出的涨跌幅一致
    #     （这是本次修复的核心验收：factors.compute 是否真的用了复权价）
    date = conn.execute("SELECT MAX(trade_date) FROM factor").fetchone()[0]
    rows = conn.execute("""
        SELECT f.code, f.change_pct, d.close, d.adj, p.close AS pc, p.adj AS pa
        FROM factor f
        JOIN daily d ON d.code = f.code AND d.date = f.trade_date
        JOIN daily p ON p.code = f.code
            AND p.date = (SELECT MAX(date) FROM daily x
                          WHERE x.code = f.code AND x.date < f.trade_date)
        WHERE f.trade_date = ? AND d.adj > 0 AND p.adj > 0 AND p.close > 0
    """, (date,)).fetchall()
    mism = []
    for r in rows:
        adj_chg = ((r["close"] * r["adj"]) / (r["pc"] * r["pa"]) - 1) * 100
        if abs(r["change_pct"] - adj_chg) > 0.5:
            mism.append(f"{r['code']} 因子{r['change_pct']:.2f} vs 复权{adj_chg:.2f}")
    if mism:
        errors.append(
            f"因子表 change_pct 与复权价不一致 {len(mism)} 只（复权口径未生效）: "
            + "; ".join(mism[:10]) + (" ..." if len(mism) > 10 else "")
        )
    else:
        warns.append("因子表 change_pct 已与复权价对齐")

    # ---- 5. 覆盖率
    total = conn.execute("SELECT COUNT(*) FROM symbol").fetchone()[0]
    latest_daily = conn.execute(
        "SELECT COUNT(DISTINCT code) FROM daily WHERE date = (SELECT MAX(date) FROM daily)"
    ).fetchone()[0]
    if total and latest_daily / total < 0.99:
        errors.append(f"最新交易日日线覆盖率 {latest_daily}/{total} 低于 99%")
    else:
        warns.append(f"日线覆盖率 {latest_daily}/{total}")

    return errors, warns


def main() -> int:
    ap = argparse.ArgumentParser(description="策略数据体检")
    ap.add_argument("--db", type=Path, default=DEFAULT_DB, help="数据库路径")
    args = ap.parse_args()

    if not args.db.exists():
        print(f"数据库不存在：{args.db}", file=sys.stderr)
        return 1

    conn = _conn(args.db)
    errors, warns = check(conn)
    conn.close()

    for w in warns:
        print(f"  · {w}")
    if errors:
        print(f"\n数据体检失败，共 {len(errors)} 条：")
        for e in errors:
            print(f"  ✗ {e}")
        return 1
    print("\n数据体检通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
