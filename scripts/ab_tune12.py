"""Round12: short / ultra-short oriented search from current STRATEGY_MAP.

Focus:
  - daban/second: weight micro-grid + short ATR; keep dual-window soft lift
  - dayvol: ultra-short sample quality (amp/change/ts/mainflow) — biggest headroom
  - trend: soft weight / short hold micro only (prior rounds saturated)
"""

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
WR_SLACK = 0.05
DD_SLACK = 0.002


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
        return False, f"no-ret dret={dr:+.4f} dwr={dw:+.2f} ddd={dd:+.4f}"
    if dw < -WR_SLACK or dd < -DD_SLACK:
        return False, f"hurt dret={dr:+.4f} dwr={dw:+.2f} ddd={dd:+.4f}"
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


def _limit_filters(*extra: dict) -> list[dict]:
    base = [
        {"field": "limit_up", "op": "is", "value": True},
        {"field": "amount", "op": ">=", "value": 0.5},
        {"field": "ind_limit_cnt", "op": ">=", "value": 2},
        {"field": "volratio", "op": ">=", "value": 1.05},
    ]
    return base + list(extra)


def _dayvol_filters(**kw) -> list[dict]:
    amp_lo = kw.get("amp_lo", 3.0)
    amp_hi = kw.get("amp_hi", 10)
    amt = kw.get("amt", 0.8)
    chg_lo = kw.get("chg_lo", -6)
    vr = kw.get("vr", 1.2)
    extra = kw.get("extra") or []
    out = [
        {"field": "amp5", "op": ">=", "value": amp_lo},
        {"field": "amp5", "op": "<=", "value": amp_hi},
        {"field": "amount", "op": ">=", "value": amt},
        {"field": "change_pct", "op": "<", "value": 0},
        {"field": "change_pct", "op": ">=", "value": chg_lo},
        {"field": "volratio", "op": ">=", "value": vr},
        {"field": "mainflow", "op": ">", "value": 0},
        {"field": "above_ma20", "op": "is", "value": True},
        {"field": "limit_up", "op": "is", "value": False},
    ]
    out.extend(extra)
    return out


def _trend_filters(**kw) -> list[dict]:
    return [
        {"field": "mom5", "op": "<=", "value": kw.get("mom5", 12)},
        {"field": "mom60", "op": "<=", "value": kw.get("mom60", 45)},
        {"field": "volratio", "op": ">=", "value": kw.get("vr", 1.3)},
        {"field": "mom20", "op": ">=", "value": kw.get("mom20", 8)},
        {"field": "above_ma20", "op": "is", "value": True},
    ]


def main() -> int:
    from alphaforge_engine.market import get_market, reset_market
    from alphaforge_engine.selector import STRATEGY_MAP
    from alphaforge_api.deps import store

    reset_market()
    mkt = get_market()
    profile = store().profile()

    candidates = {
        "daban": [
            ("w_vr27", {"weights": {
                "ind_limit_cnt": 0.27, "volratio": 0.27,
                "ind_strength": 0.28, "ind_rank_pct": 0.18,
            }}),
            ("w_vr28", {"weights": {
                "ind_limit_cnt": 0.26, "volratio": 0.28,
                "ind_strength": 0.28, "ind_rank_pct": 0.18,
            }}),
            ("w_str29", {"weights": {
                "ind_limit_cnt": 0.26, "volratio": 0.26,
                "ind_strength": 0.30, "ind_rank_pct": 0.18,
            }}),
            ("w_rank20", {"weights": {
                "ind_limit_cnt": 0.26, "volratio": 0.26,
                "ind_strength": 0.28, "ind_rank_pct": 0.20,
            }}),
            ("w_il30", {"weights": {
                "ind_limit_cnt": 0.30, "volratio": 0.26,
                "ind_strength": 0.26, "ind_rank_pct": 0.18,
            }}),
            ("stop205", {"stop_atr": 2.05}),
            ("stop210", {"stop_atr": 2.10}),
            ("tp1_25", {"tp1_atr": 2.5, "tp2_atr": 6.0}),
            ("tp1_255", {"tp1_atr": 2.55, "tp2_atr": 6.0}),
            ("ts10", {"time_stop": 10}),
            ("ts9", {"time_stop": 9}),
            ("ts8", {"time_stop": 8}),
            ("vr110", {"filters": _limit_filters(
                # replaced below
            )}),
            ("amt055", {"filters": [
                {"field": "limit_up", "op": "is", "value": True},
                {"field": "amount", "op": ">=", "value": 0.55},
                {"field": "ind_limit_cnt", "op": ">=", "value": 2},
                {"field": "volratio", "op": ">=", "value": 1.05},
            ]}),
            ("vr110f", {"filters": [
                {"field": "limit_up", "op": "is", "value": True},
                {"field": "amount", "op": ">=", "value": 0.5},
                {"field": "ind_limit_cnt", "op": ">=", "value": 2},
                {"field": "volratio", "op": ">=", "value": 1.10},
            ]}),
            ("mf_gt0", {"filters": [
                {"field": "limit_up", "op": "is", "value": True},
                {"field": "amount", "op": ">=", "value": 0.5},
                {"field": "ind_limit_cnt", "op": ">=", "value": 2},
                {"field": "volratio", "op": ">=", "value": 1.05},
                {"field": "mainflow", "op": ">", "value": 0},
            ]}),
            ("w_vr27_s210", {
                "stop_atr": 2.10,
                "weights": {
                    "ind_limit_cnt": 0.27, "volratio": 0.27,
                    "ind_strength": 0.28, "ind_rank_pct": 0.18,
                },
            }),
            ("w_vr28_ts10", {
                "time_stop": 10,
                "weights": {
                    "ind_limit_cnt": 0.26, "volratio": 0.28,
                    "ind_strength": 0.28, "ind_rank_pct": 0.18,
                },
            }),
            ("gap055", {"gap_band": [0.55, 7]}),
            ("gap045", {"gap_band": [0.45, 7]}),
        ],
        "second": [
            ("w_str27", {"weights": {
                "ind_limit_cnt": 0.33, "volratio": 0.24,
                "ind_strength": 0.27, "ind_rank_pct": 0.16,
            }}),
            ("w_str28", {"weights": {
                "ind_limit_cnt": 0.32, "volratio": 0.24,
                "ind_strength": 0.28, "ind_rank_pct": 0.16,
            }}),
            ("w_vr25", {"weights": {
                "ind_limit_cnt": 0.33, "volratio": 0.25,
                "ind_strength": 0.26, "ind_rank_pct": 0.16,
            }}),
            ("w_vr26", {"weights": {
                "ind_limit_cnt": 0.32, "volratio": 0.26,
                "ind_strength": 0.26, "ind_rank_pct": 0.16,
            }}),
            ("w_il36", {"weights": {
                "ind_limit_cnt": 0.36, "volratio": 0.24,
                "ind_strength": 0.24, "ind_rank_pct": 0.16,
            }}),
            ("stop205", {"stop_atr": 2.05}),
            ("stop210", {"stop_atr": 2.10}),
            ("tp1_25", {"tp1_atr": 2.5, "tp2_atr": 6.0}),
            ("ts9", {"time_stop": 9}),
            ("ts8", {"time_stop": 8}),
            ("mf_gt0", {"filters": [
                {"field": "limit_up", "op": "is", "value": True},
                {"field": "amount", "op": ">=", "value": 0.5},
                {"field": "ind_limit_cnt", "op": ">=", "value": 2},
                {"field": "volratio", "op": ">=", "value": 1.05},
                {"field": "mainflow", "op": ">", "value": 0},
            ]}),
            ("vr110f", {"filters": [
                {"field": "limit_up", "op": "is", "value": True},
                {"field": "amount", "op": ">=", "value": 0.5},
                {"field": "ind_limit_cnt", "op": ">=", "value": 2},
                {"field": "volratio", "op": ">=", "value": 1.10},
            ]}),
            ("w_str27_s210", {
                "stop_atr": 2.10,
                "weights": {
                    "ind_limit_cnt": 0.33, "volratio": 0.24,
                    "ind_strength": 0.27, "ind_rank_pct": 0.16,
                },
            }),
            ("w_vr26_s210", {
                "stop_atr": 2.10,
                "weights": {
                    "ind_limit_cnt": 0.32, "volratio": 0.26,
                    "ind_strength": 0.26, "ind_rank_pct": 0.16,
                },
            }),
            ("gap055", {"gap_band": [0.55, 7]}),
            ("amt055", {"filters": [
                {"field": "limit_up", "op": "is", "value": True},
                {"field": "amount", "op": ">=", "value": 0.55},
                {"field": "ind_limit_cnt", "op": ">=", "value": 2},
                {"field": "volratio", "op": ">=", "value": 1.05},
            ]}),
        ],
        "dayvol": [
            # ultra-short: expand quality sample / tighten rebound band
            ("chg_5", {"filters": _dayvol_filters(chg_lo=-5)}),
            ("chg_4", {"filters": _dayvol_filters(chg_lo=-4)}),
            ("amp35_9", {"filters": _dayvol_filters(amp_lo=3.5, amp_hi=9)}),
            ("amp32_95", {"filters": _dayvol_filters(amp_lo=3.2, amp_hi=9.5)}),
            ("amt10", {"filters": _dayvol_filters(amt=1.0)}),
            ("amt09", {"filters": _dayvol_filters(amt=0.9)}),
            ("vr125", {"filters": _dayvol_filters(vr=1.25)}),
            ("vr13", {"filters": _dayvol_filters(vr=1.3)}),
            ("ts3", {"time_stop": 3}),
            ("ts3_s125", {"time_stop": 3, "stop_atr": 1.25}),
            ("ts3_tp24", {"time_stop": 3, "tp1_atr": 2.4}),
            ("mom5_neg", {"filters": _dayvol_filters(extra=[
                {"field": "mom5", "op": "<", "value": 0},
            ])}),
            ("mom5_m3", {"filters": _dayvol_filters(extra=[
                {"field": "mom5", "op": ">=", "value": -8},
                {"field": "mom5", "op": "<=", "value": 3},
            ])}),
            ("w_mf35", {"weights": {
                "mainflow": 0.35, "volratio": 0.32, "amp5": 0.18, "mom20": 0.15,
            }}),
            ("w_amp22", {"weights": {
                "mainflow": 0.28, "volratio": 0.35, "amp5": 0.22, "mom20": 0.15,
            }}),
            ("w_mom18", {"weights": {
                "mainflow": 0.28, "volratio": 0.34, "amp5": 0.20, "mom20": 0.18,
            }}),
            ("tp1_235", {"tp1_atr": 2.35}),
            ("tp1_232", {"tp1_atr": 2.32}),
            ("stop132", {"stop_atr": 1.32}),
            ("stop128", {"stop_atr": 1.28}),
            ("tp2_36", {"tp2_atr": 3.6}),
            ("tp2_37", {"tp2_atr": 3.7}),
            # gap_off alone hurts 250 dd; pair with tighter band / stop
            ("gapoff_chg4", {
                "gap_gate": False,
                "filters": _dayvol_filters(chg_lo=-4),
            }),
            ("gapoff_s128_chg4", {
                "gap_gate": False, "stop_atr": 1.28,
                "filters": _dayvol_filters(chg_lo=-4),
            }),
            ("gapoff_amt10_s128", {
                "gap_gate": False, "stop_atr": 1.28,
                "filters": _dayvol_filters(amt=1.0),
            }),
            ("chg4_vr125", {"filters": _dayvol_filters(chg_lo=-4, vr=1.25)}),
            ("chg4_ts3", {
                "time_stop": 3,
                "filters": _dayvol_filters(chg_lo=-4),
            }),
            ("amp35_chg4", {"filters": _dayvol_filters(amp_lo=3.5, amp_hi=9, chg_lo=-4)}),
            ("top1", {"top_n": 1}),
            ("ma40", {"market_ma": 40}),
            ("ma70", {"market_ma": 70}),
        ],
        "trend": [
            ("w_vr15", {"weights": {
                "mom20": 0.32, "mom60": 0.24, "dist_high": 0.22,
                "volratio": 0.15, "vol20": 0.07,
            }}),
            ("w_vr14", {"weights": {
                "mom20": 0.32, "mom60": 0.25, "dist_high": 0.22,
                "volratio": 0.14, "vol20": 0.07,
            }}),
            ("w_dh23", {"weights": {
                "mom20": 0.32, "mom60": 0.25, "dist_high": 0.23,
                "volratio": 0.13, "vol20": 0.07,
            }}),
            ("w_m20_34", {"weights": {
                "mom20": 0.34, "mom60": 0.24, "dist_high": 0.22,
                "volratio": 0.13, "vol20": 0.07,
            }}),
            ("w_v20_08", {"weights": {
                "mom20": 0.32, "mom60": 0.25, "dist_high": 0.22,
                "volratio": 0.13, "vol20": 0.08,
            }}),
            ("ts9", {"time_stop": 9}),
            ("ts5", {"time_stop": 5}),
            ("ts4", {"time_stop": 4}),
            ("vr135", {"filters": _trend_filters(vr=1.35)}),
            ("mom5_125", {"filters": _trend_filters(mom5=12.5)}),
            ("mom60_40", {"filters": _trend_filters(mom60=40)}),
            ("mom20_9", {"filters": _trend_filters(mom20=9)}),
            ("stop215", {"stop_atr": 2.15}),
            ("stop225", {"stop_atr": 2.25}),
            ("tp1_27", {"tp1_atr": 2.7}),
            ("tp2_48", {"tp2_atr": 4.8}),
            ("mpi2", {"max_per_industry": 2}),
            ("top5", {"top_n": 5}),
            ("w_vr15_ts9", {
                "time_stop": 9,
                "weights": {
                    "mom20": 0.32, "mom60": 0.24, "dist_high": 0.22,
                    "volratio": 0.15, "vol20": 0.07,
                },
            }),
        ],
    }

    # drop broken stub
    candidates["daban"] = [(n, p) for n, p in candidates["daban"] if n != "vr110"]

    accepted: list[dict] = []
    best: dict[str, dict] = {}
    near: list[dict] = []

    for sid, variants in candidates.items():
        base_spec = STRATEGY_MAP[sid]
        print(f"=== {sid} ===", flush=True)
        t0 = time.monotonic()
        base750 = go(mkt, profile, copy.deepcopy(base_spec), 750)
        base250 = go(mkt, profile, copy.deepcopy(base_spec), 250)
        print(
            f"  base 750 ret={base750['ret']:.4f} wr={base750['wr']:.2f} "
            f"dd={base750['dd']:.4f} n={base750['n']} | "
            f"250 ret={base250['ret']:.4f} wr={base250['wr']:.2f} "
            f"dd={base250['dd']:.4f} ({time.monotonic() - t0:.1f}s)",
            flush=True,
        )
        for name, patch in variants:
            spec = copy.deepcopy(base_spec)
            spec.update(patch)
            m750 = go(mkt, profile, spec, 750)
            ok750, msg750 = lift_ok(base750, m750)
            m250 = go(mkt, profile, spec, 250)
            ok250, msg250 = lift_ok(base250, m250)
            flat250 = (
                abs(m250["ret"] - base250["ret"]) <= EPS
                and m250["wr"] + WR_SLACK >= base250["wr"]
                and m250["dd"] + DD_SLACK >= base250["dd"]
            )
            soft250 = (
                m250["ret"] + 0.005 + EPS >= base250["ret"]
                and m250["wr"] + WR_SLACK >= base250["wr"]
                and m250["dd"] + DD_SLACK >= base250["dd"]
            )
            dual = ok750 and (ok250 or flat250)
            tag = " DUAL-OK" if dual else (" SOFT" if ok750 and soft250 else "")
            print(f"  {name:22} 750={msg750} | 250={msg250}{tag}", flush=True)
            row = {"sid": sid, "name": name, "patch": patch, "m750": m750, "m250": m250}
            if dual:
                accepted.append(row)
                prev = best.get(sid)
                if prev is None or m750["ret"] > prev["m750"]["ret"]:
                    best[sid] = row
            elif ok750 and soft250:
                near.append(row)

    out = ROOT / "data" / "ab_tune12_accept.json"
    out.write_text(
        json.dumps(
            {"accepted": accepted, "best": best, "near": near},
            ensure_ascii=False, indent=2, default=str,
        ),
        encoding="utf-8",
    )
    print(f"\nwrote {len(accepted)} dual-ok {len(near)} soft best={list(best)} -> {out}", flush=True)
    for sid, row in best.items():
        print(
            f"  BEST {sid}/{row['name']}: 750 ret={row['m750']['ret']:.4f} "
            f"wr={row['m750']['wr']:.2f} dd={row['m750']['dd']:.4f}",
            flush=True,
        )
    for row in near:
        print(
            f"  NEAR {row['sid']}/{row['name']}: 750 ret={row['m750']['ret']:.4f} "
            f"250 ret={row['m250']['ret']:.4f}",
            flush=True,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
