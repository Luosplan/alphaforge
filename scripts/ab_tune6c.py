"""daban atr_run tp2 micro; keep Pareto + dual window."""

from __future__ import annotations

import copy
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in ("packages/core", "packages/data", "packages/engine", "packages/api"):
    sys.path.insert(0, str(ROOT / p))

EPS = 1e-9


def metrics(rep):
    m = rep["metrics"]
    return {
        "ret": float(m["total_return"]),
        "wr": float(m["win_rate"]),
        "dd": float(m["max_drawdown"]),
        "cal": m.get("calmar"),
        "n": m.get("closed_count"),
    }


def pareto(base, cand):
    dr = cand["ret"] - base["ret"]
    dw = cand["wr"] - base["wr"]
    dd = cand["dd"] - base["dd"]
    worse = dr < -EPS or dw < -EPS or dd < -EPS
    better = dr > EPS or dw > EPS or dd > EPS
    if worse or not better:
        return "reject", dr, dw, dd
    parts = []
    if dr > EPS:
        parts.append("ret+")
    if dw > EPS:
        parts.append("wr+")
    if dd > EPS:
        parts.append("dd+")
    return "ACCEPT:" + ",".join(parts), dr, dw, dd


def go(mkt, profile, name, spec, days, base_m=None):
    from alphaforge_engine import backtest as bt
    t0 = time.monotonic()
    m = metrics(bt.run_backtest(
        mkt, spec, days=days, max_codes=600, capital=1_000_000.0, profile=profile,
    ))
    tag = ""
    if base_m is not None:
        v, dr, dw, dd = pareto(base_m, m)
        tag = f"  {v}  dret={dr:+.4f} dwr={dw:+.2f} ddd={dd:+.4f}"
    print(
        f"daban {name:16} d{days} ret={m['ret']!s:>8} wr={m['wr']!s:>6} "
        f"dd={m['dd']!s:>8} {time.monotonic()-t0:4.1f}s{tag}",
        flush=True,
    )
    return m


def main():
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_api.deps import store

    reset_market()
    mkt = get_market()
    profile = store().profile()
    base = STRATEGY_MAP["daban"]
    b750 = go(mkt, profile, "baseline", copy.deepcopy(base), 750)
    cands = []
    for tp2 in (5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.8):
        patch = {"stop_atr": 2.2, "tp1_atr": 2.6, "tp2_atr": tp2}
        spec = copy.deepcopy(base)
        spec.update(patch)
        m = go(mkt, profile, f"tp2_{tp2}", spec, 750, b750)
        if pareto(b750, m)[0].startswith("ACCEPT"):
            cands.append((tp2, patch, m))
    # also try w_mix + atr_run
    for name, patch in [
        ("w_mix", {"weights": {
            "ind_limit_cnt": 0.32, "volratio": 0.28,
            "ind_strength": 0.24, "ind_rank_pct": 0.16,
        }}),
        ("w_mix_tp55", {
            "weights": {
                "ind_limit_cnt": 0.32, "volratio": 0.28,
                "ind_strength": 0.24, "ind_rank_pct": 0.16,
            },
            "stop_atr": 2.2, "tp1_atr": 2.6, "tp2_atr": 5.5,
        }),
        ("w_mix_tp52", {
            "weights": {
                "ind_limit_cnt": 0.32, "volratio": 0.28,
                "ind_strength": 0.24, "ind_rank_pct": 0.16,
            },
            "stop_atr": 2.2, "tp1_atr": 2.6, "tp2_atr": 5.2,
        }),
    ]:
        spec = copy.deepcopy(base)
        spec.update(patch)
        m = go(mkt, profile, name, spec, 750, b750)
        if pareto(b750, m)[0].startswith("ACCEPT"):
            cands.append((name, patch, m))

    accepted = []
    if cands:
        b250 = go(mkt, profile, "baseline", copy.deepcopy(base), 250)
        for name, patch, m750 in cands:
            spec = copy.deepcopy(base)
            spec.update(patch)
            label = name if isinstance(name, str) else f"tp2_{name}"
            m250 = go(mkt, profile, label, spec, 250, b250)
            if pareto(b250, m250)[0].startswith("ACCEPT"):
                accepted.append({
                    "name": label, "patch": patch, "m750": m750, "m250": m250,
                })
                print(f"  DUAL-OK {label}", flush=True)
            else:
                print(f"  250-fail {label}", flush=True)

    out = ROOT / "data" / "ab_tune6c_accept.json"
    out.write_text(json.dumps(accepted, ensure_ascii=False, indent=2, default=str),
                   encoding="utf-8")
    print(f"wrote {len(accepted)} -> {out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
