"""Round10: lift from CURRENT STRATEGY_MAP. Soft dual-window: ret up both; wr/dd not worse beyond tiny eps."""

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
WR_SLACK = 0.05   # allow 0.05pp wr noise
DD_SLACK = 0.002  # allow 0.2pp dd noise


def metrics(rep: dict) -> dict:
    m = rep["metrics"]
    return {
        "ret": float(m["total_return"]),
        "wr": float(m["win_rate"]),
        "dd": float(m["max_drawdown"]),
        "cal": m.get("calmar"),
        "pf": m.get("profit_factor"),
        "n": m.get("closed_count"),
        "ann": m.get("annual_return"),
    }


def lift_ok(base: dict, cand: dict) -> tuple[bool, str]:
    dr = cand["ret"] - base["ret"]
    dw = cand["wr"] - base["wr"]
    dd = cand["dd"] - base["dd"]
    if dr <= EPS:
        return False, f"reject dret={dr:+.4f} dwr={dw:+.2f} ddd={dd:+.4f}"
    if dw < -WR_SLACK or dd < -DD_SLACK:
        return False, f"reject dret={dr:+.4f} dwr={dw:+.2f} ddd={dd:+.4f}"
    parts = ["ret+"]
    if dw > EPS:
        parts.append("wr+")
    if dd > EPS:
        parts.append("dd+")
    return True, "LIFT:" + ",".join(parts) + f" dret={dr:+.4f} dwr={dw:+.2f} ddd={dd:+.4f}"


def go(mkt, profile, spec, days: int) -> dict:
    from alphaforge_engine import backtest as bt
    return metrics(bt.run_backtest(
        mkt, spec, days=days, max_codes=600, capital=1_000_000.0, profile=profile,
    ))


def main() -> int:
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_api.deps import store

    reset_market()
    mkt = get_market()
    profile = store().profile()

    daban = STRATEGY_MAP["daban"]
    second = STRATEGY_MAP["second"]
    trend = STRATEGY_MAP["trend"]
    dayvol = STRATEGY_MAP["dayvol"]

    candidates = {
        "daban": [
            ("ts12", {"time_stop": 12}),
            ("ts13", {"time_stop": 13}),
            ("sent7", {"sent_min_top": 7}),
            ("gap04", {"gap_band": [0.4, 7]}),
            ("gap03", {"gap_band": [0.3, 7]}),
            ("gap05_8", {"gap_band": [0.5, 8]}),
            ("w_str30", {"weights": {
                "ind_limit_cnt": 0.28, "volratio": 0.22,
                "ind_strength": 0.30, "ind_rank_pct": 0.20,
            }}),
            ("w_ilift", {"weights": {
                "ind_limit_cnt": 0.34, "volratio": 0.22,
                "ind_strength": 0.26, "ind_rank_pct": 0.18,
            }}),
            ("top2", {"top_n": 2}),
            ("top4", {"top_n": 4}),
            ("stop20", {"stop_atr": 2.0, "tp1_atr": 2.5, "tp2_atr": 6.0}),
            ("tp1_28", {"tp1_atr": 2.8, "tp2_atr": 6.0}),
            ("amt06", {"filters": [
                {"field": "limit_up", "op": "is", "value": True},
                {"field": "amount", "op": ">=", "value": 0.6},
                {"field": "ind_limit_cnt", "op": ">=", "value": 2},
                {"field": "volratio", "op": ">=", "value": 1.05},
            ]}),
            ("vr108", {"filters": [
                {"field": "limit_up", "op": "is", "value": True},
                {"field": "amount", "op": ">=", "value": 0.5},
                {"field": "ind_limit_cnt", "op": ">=", "value": 2},
                {"field": "volratio", "op": ">=", "value": 1.08},
            ]}),
            ("ts12_gap04", {"time_stop": 12, "gap_band": [0.4, 7]}),
            ("ts12_wstr", {
                "time_stop": 12,
                "weights": {
                    "ind_limit_cnt": 0.28, "volratio": 0.22,
                    "ind_strength": 0.30, "ind_rank_pct": 0.20,
                },
            }),
        ],
        "second": [
            ("ts11", {"time_stop": 11}),
            ("ts12", {"time_stop": 12}),
            ("sent7", {"sent_min_top": 7}),
            ("gap04", {"gap_band": [0.4, 7]}),
            ("gap03", {"gap_band": [0.3, 7]}),
            ("w_str", {"weights": {
                "ind_limit_cnt": 0.34, "volratio": 0.22,
                "ind_strength": 0.26, "ind_rank_pct": 0.18,
            }}),
            ("w_more", {"weights": {
                "ind_limit_cnt": 0.42, "volratio": 0.22,
                "ind_strength": 0.20, "ind_rank_pct": 0.16,
            }}),
            ("top2", {"top_n": 2}),
            ("stop20", {"stop_atr": 2.0, "tp1_atr": 2.5, "tp2_atr": 6.0}),
            ("tp1_28", {"tp1_atr": 2.8, "tp2_atr": 6.0}),
            ("ts11_gap04", {"time_stop": 11, "gap_band": [0.4, 7]}),
            ("ts12_wstr", {
                "time_stop": 12,
                "weights": {
                    "ind_limit_cnt": 0.34, "volratio": 0.22,
                    "ind_strength": 0.26, "ind_rank_pct": 0.18,
                },
            }),
        ],
        "trend": [
            ("top2", {"top_n": 2}),
            ("ts7", {"time_stop": 7}),
            ("ts6", {"time_stop": 6}),
            ("w_dh", {"weights": {
                "mom20": 0.30, "mom60": 0.24, "dist_high": 0.26,
                "volratio": 0.13, "vol20": 0.07,
            }}),
            ("stop20", {"stop_atr": 2.0, "tp1_atr": 2.6, "tp2_atr": 5.0}),
            ("mom5_11", {"filters": [
                {"field": "mom5", "op": "<=", "value": 11},
                {"field": "mom60", "op": "<=", "value": 45},
                {"field": "volratio", "op": ">=", "value": 1.3},
                {"field": "mom20", "op": ">=", "value": 8},
                {"field": "above_ma20", "op": "is", "value": True},
            ]}),
            ("ma100", {"market_ma": 100}),
            ("ma90", {"market_ma": 90}),
        ],
        "dayvol": [
            ("stop12", {"stop_atr": 1.2}),
            ("stop125", {"stop_atr": 1.25}),
            ("tp24", {"tp1_atr": 2.4}),
            ("tp40", {"tp2_atr": 4.0}),
            ("tp24_40", {"tp1_atr": 2.4, "tp2_atr": 4.0}),
            ("w_vol38", {"weights": {
                "mainflow": 0.28, "volratio": 0.38, "amp5": 0.20, "mom20": 0.14,
            }}),
            ("w_amp", {"weights": {
                "mainflow": 0.28, "volratio": 0.32, "amp5": 0.25, "mom20": 0.15,
            }}),
            ("amp28", {"filters": [
                {"field": "amp5", "op": ">=", "value": 2.8},
                {"field": "amp5", "op": "<=", "value": 10},
                {"field": "amount", "op": ">=", "value": 0.8},
                {"field": "change_pct", "op": "<", "value": 0},
                {"field": "change_pct", "op": ">=", "value": -6},
                {"field": "volratio", "op": ">=", "value": 1.2},
                {"field": "mainflow", "op": ">", "value": 0},
                {"field": "above_ma20", "op": "is", "value": True},
                {"field": "limit_up", "op": "is", "value": False},
            ]}),
            ("top3", {"top_n": 3}),
            ("gap_off", {"gap_gate": False}),
            ("stop12_tp40", {"stop_atr": 1.2, "tp2_atr": 4.0}),
        ],
    }

    accepted: list[dict] = []
    best: dict[str, dict] = {}

    for sid, variants in candidates.items():
        base_spec = STRATEGY_MAP[sid]
        print(f"=== {sid} ===", flush=True)
        b750 = go(mkt, profile, copy.deepcopy(base_spec), 750)
        b250 = go(mkt, profile, copy.deepcopy(base_spec), 250)
        print(
            f"  base 750 ret={b750['ret']:.4f} wr={b750['wr']:.2f} dd={b750['dd']:.4f} "
            f"n={b750['n']} | 250 ret={b250['ret']:.4f} wr={b250['wr']:.2f} "
            f"dd={b250['dd']:.4f}",
            flush=True,
        )
        for name, patch in variants:
            spec = copy.deepcopy(base_spec)
            spec.update(patch)
            m750 = go(mkt, profile, spec, 750)
            ok750, msg750 = lift_ok(b750, m750)
            m250 = go(mkt, profile, spec, 250)
            ok250, msg250 = lift_ok(b250, m250)
            # 250: allow flat ret if not worse (exact equal) when 750 lifts hard
            flat250 = (
                abs(m250["ret"] - b250["ret"]) <= EPS
                and m250["wr"] + WR_SLACK >= b250["wr"]
                and m250["dd"] + DD_SLACK >= b250["dd"]
            )
            dual = ok750 and (ok250 or flat250)
            tag = " DUAL-OK" if dual else ""
            if dual and flat250 and not ok250:
                tag = " DUAL-OK(250flat)"
            print(f"  {name:16} 750={msg750} | 250={msg250}{tag}", flush=True)
            if dual:
                row = {
                    "sid": sid, "name": name, "patch": patch,
                    "m750": m750, "m250": m250,
                }
                accepted.append(row)
                if sid not in best or m750["ret"] > best[sid]["m750"]["ret"]:
                    best[sid] = row

    out = ROOT / "data" / "ab_tune10_accept.json"
    out.write_text(
        json.dumps({"accepted": accepted, "best": best}, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    print(f"\nwrote {len(accepted)} best={list(best)} -> {out}", flush=True)
    for sid, row in best.items():
        print(
            f"  BEST {sid}/{row['name']}: 750 ret={row['m750']['ret']:.4f} "
            f"wr={row['m750']['wr']:.2f} dd={row['m750']['dd']:.4f}",
            flush=True,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
