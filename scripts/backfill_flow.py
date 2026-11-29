"""全市场资金流历史回填：每只票拉 500 天，补齐 2 年资金流。"""
from __future__ import annotations
import sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
for p in ("packages/core", "packages/data"):
    sys.path.insert(0, str(ROOT / p))

from concurrent.futures import ThreadPoolExecutor, as_completed
from alphaforge_data.repo import Repo
from alphaforge_data.sources import sina

DAYS = 500
repo = Repo()
codes = [s["code"] for s in repo.universe()]
conn = repo.conn
written = 0

def flush(batch):
    global written
    conn.execute("BEGIN")
    n = 0
    for code, rows in batch:
        if not rows:
            continue
        conn.executemany(
            "INSERT INTO flow(code, date, main_net, small_net, mid_net, large_net, "
            "xlarge_net, main_ratio) VALUES(?,?,?,?,?,?,?,?) "
            "ON CONFLICT(code, date) DO UPDATE SET main_net=excluded.main_net, "
            "small_net=excluded.small_net, mid_net=excluded.mid_net, "
            "large_net=excluded.large_net, xlarge_net=excluded.xlarge_net, "
            "main_ratio=excluded.main_ratio",
            [(code, r["date"], r["main_net"], r["small_net"], r["mid_net"],
              r["large_net"], r["xlarge_net"], r["main_ratio"]) for r in rows],
        )
        n += len(rows)
    conn.execute("COMMIT")
    written += n

t0 = time.time()
batch = []
empty = 0
with ThreadPoolExecutor(max_workers=24) as pool:
    futures = {pool.submit(sina.money_flow, c, DAYS): c for c in codes}
    for i, fut in enumerate(as_completed(futures), 1):
        code = futures[fut]
        try:
            rows = fut.result()
        except Exception:
            rows = []
        if not rows:
            empty += 1
        batch.append((code, rows))
        if len(batch) >= 150:
            flush(batch)
            batch.clear()
            if i % 600 == 0:
                print(f"  {i}/{len(codes)} ({time.time()-t0:.0f}s)", flush=True)
    if batch:
        flush(batch)

print(f"完成: {len(codes)} 只, 写入 {written} 行, 空 {empty} 只, 耗时 {time.time()-t0:.0f}s", flush=True)
