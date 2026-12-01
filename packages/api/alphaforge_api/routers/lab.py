"""策略实验室（M10）：策略回测、遗传自进化、模拟盘、全策略计划卡。

这一层只做三件事：**取 spec、调引擎、落盘**。所有数值口径都在 `engine` 里，
路由层不重新算一遍——否则「后端算的胜率」和「前端看到的胜率」迟早会打架。

长任务（进化）沿用 `routers/data.py` 的套路：`POST` 只负责发起并立即返回，
进度靠轮询 `/lab/evolve/status`。同一时刻只允许一个进化任务，
重复发起拿到 409 而不是排一队把 CPU 压满。
"""

from __future__ import annotations

import datetime as dt
import threading
import time

from fastapi import APIRouter, HTTPException, Request

from alphaforge_core.schemas import (LabBacktestRequest, LabEvolveRequest,
                                     LabOrderRequest, LabPaperRequest)
from alphaforge_engine import backtest as bt
from alphaforge_engine import harness, paper
from alphaforge_engine.selector import STRATEGY_MAP, normalize_spec, strategy_list

from ..deps import market, ok, store
from ..lab_store import get_lab

router = APIRouter(prefix="/lab", tags=["lab"])


# ------------------------------------------------------------------ 取 spec
def _spec_of(strategy: str, inline: dict | None = None) -> dict:
    """取一条策略的 spec，并保证 `top_n` / `max_per_industry` 一定有值。

    `STRATEGY_MAP` 里的内置策略只写了 `max_per_industry`，`top_n` 是靠
    `normalize_spec` 补的默认值——而策略列表页展示的正是补齐后的值。
    直接返回原始字典的话，`spec["top_n"]` 是缺失的，回测会退回
    `backtest.DEFAULTS`：界面写一个数、实际按另一个数跑，而且看不出来。
    """
    if inline:
        base = {**inline, "id": inline.get("id") or "inline",
                "name": inline.get("name") or "内联策略"}
    elif strategy in STRATEGY_MAP:
        base = {**STRATEGY_MAP[strategy], "id": strategy}
    else:
        base = None
        for item in store().strategies():
            if item["id"] == strategy:
                base = item
                break
        if base is None:
            raise HTTPException(status_code=404, detail="策略不存在")
    norm = normalize_spec(base)
    for key in ("top_n", "max_per_industry"):
        base[key] = norm[key]
    return base


def _roster() -> list[dict]:
    """内置 + 自定义，按用户在左栏拖出来的顺序排。

    顺序表里可能有已删除的 id、也可能漏掉新建的那条：前者丢掉，后者追加到末尾。
    这样「存了顺序」和「能看见全部战法」两件事不会互相打架。
    """
    rows = strategy_list(store().strategies())
    rank = {sid: i for i, sid in enumerate(store().lab_order())}
    return sorted(rows, key=lambda r: (rank.get(r["id"], len(rank)), rows.index(r)))


def _remove_strategy(strategy_id: str) -> dict:
    """删一条自定义战法，连带清掉它的账户、回测与进化。

    内置战法不在这里删：它们是代码里的策略定义，删掉要改代码，
    走 `DELETE /select/strategies` 也会被拒绝（接口层的同一道门）。
    """
    if strategy_id in STRATEGY_MAP:
        raise HTTPException(status_code=400, detail="内置战法不可删除")
    try:
        store().delete_strategy(strategy_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="战法不存在")
    get_lab().purge(strategy_id)
    return {"deleted": strategy_id}



# 账户快照里**允许覆盖代码声明**的字段：只有进化真正写进 spec 的那一项。
# 其余一律以代码为准：
# - filters / sort / pool_limit_* / board_tiers / gap_band / desc 是策略定义，
#   冻结在采纳那天就等于「改了代码却不生效」；
# - time_stop / top_n 是**搜索边界**的锚点（见 `harness.bounds_for`），一旦
#   被账户里的运行值覆盖，下一轮的区间会从 1~7 漂到 5~11，几代之后打板
#   就悄悄变成中线。它们的运行值走 `_live_params`，不走 spec。
_LIVE_OVERRIDE = frozenset({"weights"})


def _live_spec(strategy: str, inline: dict | None = None) -> dict:
    """当前真正在跑的策略定义：采纳过进化的账户，用它自己那份权重。

    进化、回测、详情都必须从这里出发。以前一律用 `STRATEGY_MAP` 的声明值，
    采纳后的权重只落在账户里，下一轮读不到——搜索从同一点、同一个种子重跑，
    结果一模一样，表现就是「采纳了一次，之后再也进化不动」。

    但只能覆盖权重。账户里那份是采纳那一刻的整份 spec 快照，连 `sort` /
    `filters` 一起冻结了：代码里把打板的「按连板数降序」删掉，账户快照里的
    旧 `sort` 还会把它盖回来，页面继续按最高板选股——改了代码却不生效，
    比不生效更难查。
    """
    spec = _spec_of(strategy, inline)
    if inline:
        return spec
    acc = get_lab().account(strategy) or {}
    snap = acc.get("spec") or {}
    return {**spec, **{k: v for k, v in snap.items() if k in _LIVE_OVERRIDE}}


def _live_params(strategy: str) -> dict:
    """账户里当前生效的搜索参数，含已采纳的 ATR 三档与时间止损。

    与 `_live_spec` 分开取：`time_stop` 在 spec 里是**策略定义**（打板 3 天），
    搜索边界要按声明值算；账户里那个 6 是采纳后的运行值，只能当搜索起点，
    混进 spec 会让下一轮的边界从 1~7 漂到 4~10，几代之后打板就成了中线。
    """
    acc = get_lab().account(strategy) or {}
    params = acc.get("params") or {}
    live = {k: params[k] for k in paper.PARAM_KEYS if params.get(k) is not None}
    return harness.clamp_params(live, _live_spec(strategy))


_DECLARED_KEYS = ("top_n", "max_per_industry", "stop_atr", "tp1_atr",
                  "tp2_atr", "time_stop", "trail_atr", "trail_give")


def _declared_rev(spec: dict) -> str:
    """声明风控参数的指纹，用来判断账户里那份采纳结果是否已过期。"""
    return "|".join(f"{k}={spec.get(k)}" for k in _DECLARED_KEYS)


def _account(strategy: str, spec: dict, capital: float | None = None) -> dict:
    """取账户；没有就开一个。

    spec 的主权划分：**结构归代码，权重归账户**。

    采纳过进化之后，账户里那组权重就是唯一在用的策略，代码里的基线权重
    不再参与——两套并存只会互相打脸：`paper` 读 `account["spec"]` 选股，
    回测读 `_live_spec`，谁赢取决于调用的先后。

    但整份快照一起冻结是错的：`filters` / `sort` / 池子上限是策略的身份，
    不是进化搜出来的东西。打板账户曾经因此停在三个月前的定义上
    （`top_n=3`、`sort: limit_cnt desc`），代码写的是「1~2 连板、按题材强度
    排序」，账户却按最高板选，11-27 的候选里混进 4 连板的 002144——页面上
    看不出来，数字也像跑过的。

    反过来，没进化过的账户必须跟着声明值走，否则改了 `time_stop` 这类
    参数，老账户还按开户那天抄的值跑。以前这条还带一个 `generation = 0`
    的副作用：空账户一同步就把「已采纳」抹掉，进化结果白跑。现在不了——
    进化过就不再退回原策略，要退回就用「清空模拟盘」，那是显式动作。

    但「永不退回」会卡死另一种情况：声明的风控参数被改写，说明策略本身
    换了版本，账户里那份采纳是基于旧版本搜出来的，继续用就是拿旧解跑新题。
    所以再补一道声明指纹：`params_rev` 与当前声明不一致就重新基准化。
    声明不动时进化结果照常有效，这是两个不同的触发条件。
    """
    lab = get_lab()
    acc = lab.account(strategy)
    if acc is None:
        acc = paper.empty_account(strategy, spec.get("name") or strategy, spec,
                                  capital=capital or paper.LIVE_CAPITAL)
        lab.put_account(acc)
        return acc
    acc["spec"] = _live_spec(strategy)
    acc["name"] = spec.get("name") or acc["name"]
    rev = _declared_rev(spec)
    if int(acc.get("generation") or 0) == 0 or acc.get("params_rev") != rev:
        params = dict(acc.get("params") or {})
        for key in paper.PARAM_KEYS:
            if spec.get(key) is not None:
                params[key] = spec[key]
        # 买点属性也要跟着策略走。账户落盘的那份 params 是开户那天抄的；
        # 策略改了出手窗口（比如打板从「昨日烂板」改成「今日涨停池 +
        # 高开 1%~7%」），不同步就会出现「账户还在按上一版规则挂单」。
        # `trail_atr` 不在 `PARAM_KEYS` 里（不进基因组），但同样得跟着声明走。
        for key in ("gap_band", "gap_gate", "weak_participate",
                    "need_limit_close", "limit_close_frac", "allow_add",
                    "weak_huddle", "trail_atr", "trail_give", "leader_escape"):
            if key in spec:
                params[key] = spec[key]
        acc["params"] = params
        acc["params_rev"] = rev
    # 择时周期**不跟着上面那条规则冻结**，每次都从 spec 同步过来。
    #
    # 原因：它不是仓位参数。改 `market_ma` 只影响「以后还开不开新仓」，
    # 不改变已持仓的股数、成本、止损位，所以不存在「计划卡与账本对不上」。
    # 反过来，如果把它冻在账户里，就会出现下面这种没人看得出来的情况——
    # 风控规则从 0 改成 120 之后，回测里熊段已经空仓躲过，而账户里还留着
    # 老参数 `market_ma=0`，模拟盘照样满仓进场。这类「改了但没生效」比参数
    # 本身错了更难查：代码看着是对的，数字也像是跑过的。
    live_ma = spec.get("market_ma")
    if live_ma is not None:
        params = dict(acc.get("params") or {})
        params["market_ma"] = live_ma
        acc["params"] = params
    # 龙头跌停逃生同理：改了就要立刻生效，不能冻在开户那天。
    if "leader_escape" in spec:
        params = dict(acc.get("params") or {})
        params["leader_escape"] = bool(spec["leader_escape"])
        acc["params"] = params
    # 最终一道钳制：撮合层读的是账户里这份 params，回测读的是 `_live_params`
    # 那份。两者的差别必须为零，否则同一笔委托在页面上和回测里是两个数——
    # `tp2_atr` 上界从 10 降到 6 之后，老账户里存的 10 会一直让撮合层
    # 按「目标价 +200%」等止盈，而回测早就在 6 倍 ATR 清仓了。
    # `clamp_params` 只收窄已存在的键，不会补新键，对空账户无害。
    acc["params"] = harness.clamp_params(acc.get("params") or {}, spec)
    return acc


def _thin(rows: list, limit: int) -> list:
    if len(rows) <= limit:
        return rows
    step = max(1, len(rows) // limit)
    out = rows[::step]
    if out and out[-1] is not rows[-1]:
        out.append(rows[-1])
    return out


def _saved_backtest(strategy_id: str) -> dict | None:
    """取存档回测，但**只认当前撮合模型算出来的**。

    规则的任何改动（进场是否每天扫、止损优先级、仓位算法）都会让旧数字
    失去可比性，而界面上又看不出哪个是旧口径。实测：改成每日补仓之后，
    同一条动量策略从 -12.75% 变成 -40.08%——两个数字同时挂在卡片上，
    比「没有数字」危险得多。所以版本对不上就当没跑过，让用户重跑。
    """
    rep = get_lab().backtest(strategy_id)
    if not rep:
        return None
    if rep.get("model_version") != bt.MODEL_VERSION:
        return None
    return rep


def _brief_backtest(rep: dict | None) -> dict | None:
    if not rep:
        return None
    return {
        "available": rep.get("available"),
        "as_of": rep.get("as_of"),
        "saved_at": rep.get("saved_at"),
        "period": rep.get("period"),
        "params": rep.get("params"),
        "weights": rep.get("weights"),
        "dropped": rep.get("dropped") or [],
        "notes": rep.get("notes") or [],
        "metrics": rep.get("metrics"),
        "equity": _thin(rep.get("equity") or [], 60),
    }


def _execution_health(account: dict | None) -> dict | None:
    """从账户每日 execution 滚一份成交率 / 滑点，供毕业门槛复用。

    账户自己的流水优先（按策略拆开）；没有样本时退回自动驾驶滚动的
    `plan_health`——那是整条收盘链路真正记过挂单/成交的地方。
    """
    if account:
        rows = [r for r in (account.get("execution") or [])
                if int(r.get("order_count") or 0) > 0]
        if rows:
            orders = sum(int(r.get("order_count") or 0) for r in rows)
            filled = sum(int(r.get("filled_count") or 0) for r in rows)
            bps_num = sum(float(r.get("avg_adverse_bps") or 0) * int(r.get("order_count") or 0)
                          for r in rows if r.get("avg_adverse_bps") is not None)
            bps_den = sum(int(r.get("order_count") or 0)
                          for r in rows if r.get("avg_adverse_bps") is not None)
            return {
                "orders": orders,
                "filled": filled,
                "fill_rate": round(filled / orders * 100, 1) if orders else None,
                "avg_adverse_bps": round(bps_num / bps_den, 1) if bps_den else None,
            }
    try:
        from ..autopilot import get_pilot
        return get_pilot().status().get("plan_health") or None
    except Exception:                                    # noqa: BLE001
        return None


# ------------------------------------------------------------------ 总览
@router.get("/overview")
def overview(request: Request):
    """所有策略一格：回测水平 + 模拟盘现状 + 今日计划卡。"""
    mkt = market()
    lab = get_lab()
    accounts = lab.accounts()
    evolutions = lab.state.get("evolutions", {})

    rows: list[dict] = []
    plans: list[dict] = []
    nav_total = 0.0
    pnl_total = 0.0
    win_rates: list[float] = []
    calmars: list[float] = []
    ready_n = 0

    for item in _roster():
        sid = item["id"]
        acc = accounts.get(sid)
        snap = paper.snapshot(mkt, acc) if acc else None
        rep = _brief_backtest(_saved_backtest(sid))
        evo = evolutions.get(sid)
        graduation = harness.graduate_verdict(
            snap, execution=_execution_health(acc))
        if graduation.get("ready"):
            ready_n += 1

        if rep and rep.get("available"):
            m = rep["metrics"] or {}
            if m.get("closed_count"):
                win_rates.append(float(m.get("win_rate") or 0.0))
            calmars.append(float(m.get("calmar") or 0.0))
        if snap:
            nav_total += float(snap["summary"]["nav"])
            pnl_total += float(snap["summary"]["pnl"])
            for plan in snap["plans"]:
                plans.append({
                    **plan,
                    "strategy_id": sid,
                    "strategy_name": item["name"],
                    "strategy_generation": snap.get("generation", 0),
                })

        rows.append({
            "id": sid,
            "name": item["name"],
            "desc": item.get("desc") or "",
            "builtin": bool(item.get("builtin")),
            "spec": {k: item.get(k) for k in
                     ("weights", "filters", "sort", "top_n", "max_per_industry",
                      "exclude_st", "time_stop", "stop_atr", "tp1_atr", "tp2_atr",
                      "gap_band", "market_ma", "weak_participate", "allow_add",
                      "pool_limit_min", "pool_limit_max", "sent_min_top",
                      "gap_gate", "weak_huddle", "leader_escape")},
            "generation": int(acc.get("generation") or 0) if acc else 0,
            "started": bool(acc),
            "paper": {
                "summary": snap["summary"], "statistics": snap["statistics"],
                "last_run": snap["last_run"], "is_stale": snap["is_stale"],
                "regime": snap.get("regime"),
                "plans": len(snap["plans"]), "orders": len(snap["orders"]),
            } if snap else None,
            "backtest": rep,
            "evolution": {
                "score": (evo or {}).get("best", {}).get("score"),
                "baseline": (evo or {}).get("baseline", {}).get("score"),
                "elapsed": (evo or {}).get("elapsed"),
                "saved_at": (evo or {}).get("saved_at"),
                "history": _thin((evo or {}).get("history") or [], 20),
                # 样本外验证：没参与搜索的那段交易日，进化后还打不打得赢原始策略
                "holdout": (evo or {}).get("holdout"),
                # 该不该真换参数：edge + 连续两次一致 + 风控门槛
                "adoption": (evo or {}).get("adoption"),
            } if evo else None,
            "graduation": graduation,
        })

    return ok({
        "as_of": mkt.trade_date.isoformat() if mkt.trade_date else None,
        "ready": bool(mkt.trade_date),
        "stats": {
            "strategies": len(rows),
            "started": sum(1 for r in rows if r["started"]),
            "avg_win_rate": round(sum(win_rates) / len(win_rates), 2) if win_rates else None,
            "best_calmar": round(max(calmars), 3) if calmars else None,
            "paper_nav": round(nav_total, 2),
            "paper_pnl": round(pnl_total, 2),
            "plan_count": len(plans),
            "graduated": ready_n,
        },
        "strategies": rows,
        "plans": plans,
        "notes": [
            "全程模拟优先：胜率 / 收益 / 回撤 / 执行质量同时稳住才谈实盘（见知识库 flow）",
            "回测只用价量因子：库里的 ROE / PE / 股息率只有当前截面，没有历史序列",
            "成交价取信号次日开盘价；模拟盘每策略独立 100 万，按 T+1 开盘成交",
        ],
    })


# ------------------------------------------------------------------ 单策略
@router.get("/strategies/{strategy_id}")
def strategy_detail(request: Request, strategy_id: str):
    mkt = market()
    lab = get_lab()
    spec = _live_spec(strategy_id)
    acc = lab.account(strategy_id)
    snap = paper.snapshot(mkt, acc) if acc else None
    return ok({
        "id": strategy_id,
        "name": spec.get("name") or strategy_id,
        "spec": spec,
        "paper": snap,
        "backtest": _saved_backtest(strategy_id),
        "evolution": lab.evolution(strategy_id),
        "graduation": harness.graduate_verdict(
            snap, execution=_execution_health(acc)),
    })


@router.delete("/strategies/{strategy_id}")
def delete_strategy(request: Request, strategy_id: str):
    """删自定义战法。内置不可删——它们是代码里的定义，不是用户数据。"""
    return ok(_remove_strategy(strategy_id))


@router.put("/order")
def save_order(request: Request, payload: LabOrderRequest):
    """左栏拖拽后的顺序，整份覆盖存进 store.json。"""
    return ok({"order": store().set_lab_order(payload.order)})


# ------------------------------------------------------------------ 回测
@router.post("/backtest")
def run_backtest(request: Request, payload: LabBacktestRequest):
    """跑一遍回测并落盘。同步执行：250 天 / 600 只大约 0.1 秒，不值得异步。"""
    mkt = market()
    spec = _live_spec(payload.strategy, payload.spec)
    sid = spec["id"]
    report = bt.run_backtest(
        mkt, spec, days=payload.days, capital=payload.capital,
        params={**_live_params(payload.strategy), **(payload.params or {})},
        profile=store().profile(),
    )
    get_lab().put_backtest(sid, report)
    return ok(report)


@router.get("/backtest/{strategy_id}")
def get_backtest(request: Request, strategy_id: str):
    rep = _saved_backtest(strategy_id)
    if not rep:
        raise HTTPException(status_code=404, detail="还没有跑过回测（或旧存档已按新规则作废）")
    return ok(rep)


# ------------------------------------------------------------------ 进化
_EVOLVE_LOCK = threading.Lock()
_EVOLVE: dict = {
    "running": False, "strategy": None, "name": None,
    "generation": 0, "of": 0, "done": 0, "total": 0, "percent": 0.0,
    "best": None, "started_at": None, "finished_at": None,
    "elapsed": 0.0, "result": None, "error": None,
    # 请求了 apply 但被采纳门槛挡下时，把原因留在状态里给前端显示——
    # 否则用户只看到「没换上」却不知道是 edge 不够还是风控不合格。
    "apply_blocked": None,
}


def _apply_evolution(strategy_id: str, result: dict) -> dict:
    """把最优基因组写进账户的 spec 与结构参数，并立刻按新参重挂明日委托。

    持仓不动。收盘链路是先 `paper.step` 再进化：若不在这里 `force` 刷一遍
    计划卡，今晚挂出的仍是旧权重 / 旧 ATR，新参要到 T+2 才进场。
    """
    lab = get_lab()
    acc = lab.account(strategy_id)
    if acc is None:
        spec = result["best"]["spec"]
        acc = paper.empty_account(strategy_id, spec.get("name") or strategy_id, spec)
    before = {k: (acc.get("params") or {}).get(k) for k in paper.PARAM_KEYS}
    genome = result["best"]["genome"]
    acc["spec"] = result["best"]["spec"]
    acc["params"] = {**(acc.get("params") or {}),
                     **{k: genome[k] for k in paper.PARAM_KEYS}}
    acc["generation"] = int(acc.get("generation") or 0) + 1
    acc["fitness"] = result["best"]["score"]
    # 今天已推进过 → force 只重算计划卡，不会把止损 / 止盈再跑一遍。
    if acc.get("last_run"):
        acc, _ = paper.step(market(), acc, store().profile(), force=True)
    lab.put_account(acc)

    # AGENTS §7：改参必须进知识库。采纳是唯一真改参的入口（手点 / 收盘自动共用）。
    from alphaforge_engine import strategy_docs
    base = (result.get("baseline") or {}).get("score")
    hold = result.get("holdout") or {}
    edge = (result.get("adoption") or {}).get("edge")
    changed = [
        f"{k}: {before.get(k)} → {genome.get(k)}"
        for k in paper.PARAM_KEYS
        if before.get(k) != genome.get(k)
    ]
    lines = [
        f"- 代次 → 第 {acc['generation']} 代",
        f"- 得分 {result['best']['score']}"
        + (f"（起点 {base}）" if base is not None else ""),
    ]
    if edge is not None:
        lines.append(f"- 样本外 edge {float(edge):+.4f}"
                     + (f"，{hold.get('level')}" if hold.get("level") else ""))
    if changed:
        lines += ["", "结构参数变更", ""] + [f"- {c}" for c in changed]
    reason = (result.get("adoption") or {}).get("reason")
    if reason:
        lines += ["", f"- 采纳理由：{reason}"]
    as_of = result.get("as_of")
    strategy_docs.upsert_note(
        strategy_id, "进化采纳", "\n".join(lines),
        date=as_of if isinstance(as_of, str) and as_of else None,
    )

    return acc


def _run_evolve(payload: dict) -> None:
    t0 = time.monotonic()
    sid = payload["strategy_id"]

    def on_progress(p: dict) -> None:
        _EVOLVE.update({
            "generation": p["generation"], "of": p["of"],
            "done": p["done"], "total": p["total"],
            "percent": p["percent"], "best": p["best"],
            "elapsed": round(time.monotonic() - t0, 1),
            "eta": round((time.monotonic() - t0) / max(p["percent"], 1) * (100 - p["percent"]), 1)
            if p["percent"] else None,
        })

    try:
        # 随机种子按代次偏移：基线换成「当前生效参数」之后，如果种子还钉死，
        # 同一代连跑两次仍会走同一条搜索路径。代次是状态的一部分，带上它
        # 既保证「同一代可复现」，又让每代真的换一片山坡。
        generation = int((get_lab().account(sid) or {}).get("generation") or 0)
        result = harness.evolve(
            market(), payload["spec"],
            population=payload["population"], generations=payload["generations"],
            days=payload["days"], max_codes=payload["max_codes"],
            capital=payload["capital"], seed=payload["seed"] + generation,
            seed_params=payload.get("seed_params"),
            profile=store().profile(), progress=on_progress,
        )
        _EVOLVE["result"] = result
        if result.get("available"):
            # 采纳与否要在落盘**之前**算：put_evolution 会把上一条覆盖掉，
            # 之后就再也拿不到「上一次的样本外结论」来做一致性判断了。
            prev_raw = get_lab().evolution(sid) or {}
            # 跨版本的上一次当不存在：撮合规则或搜索区间变了之后，上一条的
            # 「win/edge」是在另一套规则下得出的，拿它做「连续两次一致」的确认
            # 等于用旧尺子量新布。与回测的 `_saved_backtest` 同一套处理，
            # 连 `adoption_runs` 的历史也一起归零——那条曲线的每一格都该同口径。
            same_version = prev_raw.get("model_version") == bt.MODEL_VERSION
            prev = prev_raw if same_version else None
            # 模拟盘执行质量进门槛：这是**整条闭环里唯一一处「复盘结果回头影响
            # 策略参数」**的地方。它不是拿一天的复盘去调参（那是拟合噪声），
            # 而是一票否决——回测假设「挂了单就成交、成交价≈开盘价」，
            # 模拟盘连续几十张单都成交不了，说明这个前提不成立，此时换参数
            # 等于把一个没被验证过的结论推到实盘前面。
            try:
                from ..autopilot import get_pilot
                health = get_pilot().status().get("plan_health") or None
            except Exception:                            # noqa: BLE001
                health = None
            result["adoption"] = harness.adopt_verdict(result, prev, paper=health)
            runs = list(prev_raw.get("adoption_runs") or []) if same_version else []
            runs.append({
                "at": dt.datetime.now().isoformat(timespec="seconds"),
                "action": result["adoption"]["action"],
                "level": result["holdout"].get("level") if result.get("holdout") else None,
                "edge": result["adoption"]["edge"],
            })
            result["adoption_runs"] = runs[-8:]
            get_lab().put_evolution(sid, result)
            # `apply` 只在门槛通过时才真的换参数：以前是「跑完就换上」，
            # 等于把每一次拟合噪声的结果都当成改进。
            if payload.get("apply") and result["adoption"]["action"] == "adopt":
                _apply_evolution(sid, result)
                _EVOLVE["applied"] = True
            elif payload.get("apply"):
                _EVOLVE["apply_blocked"] = result["adoption"]["reason"]
    except Exception as exc:                            # noqa: BLE001
        _EVOLVE["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        _EVOLVE["running"] = False
        _EVOLVE["finished_at"] = dt.datetime.now().isoformat(timespec="seconds")
        _EVOLVE["elapsed"] = round(time.monotonic() - t0, 1)
        _EVOLVE["percent"] = 100.0 if not _EVOLVE.get("error") else _EVOLVE["percent"]
        _EVOLVE["eta"] = 0


def _begin_evolve(sid: str, spec: dict, *, population: int, generations: int,
                  days: int, max_codes: int, capital: float, seed: int,
                  apply: bool, seed_params: dict | None = None) -> dict:
    """把状态机置成「正在跑」并组装 `_run_evolve` 的参数。HTTP 与收盘任务共用。"""
    _EVOLVE.update({
        "running": True, "strategy": sid, "name": spec.get("name") or sid,
        "generation": 0, "of": generations, "done": 0,
        "total": population * generations,
        "percent": 0.0, "best": None, "applied": False,
        "started_at": dt.datetime.now().isoformat(timespec="seconds"),
        "finished_at": None, "elapsed": 0.0, "eta": None,
        "result": None, "error": None, "apply_blocked": None,
    })
    return {
        "strategy_id": sid, "spec": spec, "seed_params": seed_params,
        "population": population, "generations": generations,
        "days": days, "max_codes": max_codes,
        "capital": capital, "seed": seed, "apply": apply,
    }


def run_evolve_blocking(strategy_id: str, *, apply: bool = True) -> dict:
    """同步跑一轮进化，返回采纳结论。给收盘任务调用。

    与 HTTP 入口共用 `_EVOLVE_LOCK`：两边同时跑会各搜一遍、互相覆盖结果，
    进度条也会来回跳。拿不到锁就跳过这一轮——**收盘任务不该因为
    「用户刚好手点了一次进化」而整体失败**，明天还有一轮。
    """
    if not _EVOLVE_LOCK.acquire(blocking=False):
        return {"action": "busy", "reason": "已有进化任务在跑，本轮跳过",
                "edge": None, "applied": False}
    try:
        spec = _live_spec(strategy_id)
        # 收盘任务每天为每条策略跑一轮，所以窗口必须小：60 天 × 24×6 次评估
        # 在收盘后几分钟内跑得完。以前这里是 250 天，一轮要几分钟，
        # 两条策略串起来十几分钟，收盘任务经常撞上「自动重试用尽」。
        args = _begin_evolve(spec["id"], spec, population=24, generations=6,
                             days=60, max_codes=600, capital=1_000_000,
                             seed=20261118, apply=apply,
                             seed_params=_live_params(strategy_id))
        _run_evolve(args)
        res = _EVOLVE.get("result") or {}
        adoption = res.get("adoption") or {}
        return {
            "action": adoption.get("action") or "hold",
            "reason": adoption.get("reason") or _EVOLVE.get("error") or "",
            "edge": adoption.get("edge"),
            "applied": bool(_EVOLVE.get("applied")),
        }
    finally:
        _EVOLVE_LOCK.release()


@router.post("/evolve")
def evolve(request: Request, payload: LabEvolveRequest):
    """发起遗传搜索（后台跑，立即返回）。进度看 GET /lab/evolve/status。"""
    if not _EVOLVE_LOCK.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="已有进化任务在跑")
    try:
        if _EVOLVE["running"]:
            raise HTTPException(status_code=409, detail="已有进化任务在跑")
        spec = _live_spec(payload.strategy, payload.spec)
        sid = spec["id"]
        args = _begin_evolve(
            sid, spec, population=payload.population, generations=payload.generations,
            days=payload.days, max_codes=payload.max_codes,
            capital=payload.capital, seed=payload.seed, apply=payload.apply,
            seed_params=_live_params(sid))
        threading.Thread(target=_run_evolve, args=(args,), daemon=True).start()
    finally:
        _EVOLVE_LOCK.release()
    return ok({"accepted": True, "strategy": sid,
               "evaluations": args["population"] * args["generations"]})


@router.get("/evolve/status")
def evolve_status(request: Request):
    return ok(dict(_EVOLVE))


@router.post("/evolve/apply")
def evolve_apply(request: Request, payload: LabPaperRequest):
    """把已搜到的最优基因组采纳到账户（不重跑搜索）。"""
    lab = get_lab()
    sid = payload.strategy
    if not sid:
        raise HTTPException(status_code=400, detail="缺少 strategy")
    result = lab.evolution(sid)
    if not result or not result.get("best"):
        raise HTTPException(status_code=404, detail="这条策略还没有可用的进化结果")
    acc = _apply_evolution(sid, result)
    return ok({"applied": sid, "generation": acc["generation"],
               "score": acc.get("fitness")})


# ---------------------------------------------------------------- 模拟盘
@router.post("/paper/tick")
def paper_tick(request: Request, payload: LabPaperRequest):
    """推进模拟盘：每个策略各前进一格（缺失的交易日会逐格补齐）。"""
    mkt = market()
    lab = get_lab()
    profile = store().profile()
    targets = [payload.strategy] if payload.strategy else [r["id"] for r in _roster()]
    out: dict[str, dict] = {}
    for sid in targets:
        if payload.reset:
            lab.drop_account(sid)
        spec = _live_spec(sid)
        acc = _account(sid, spec, payload.capital)
        acc, info = paper.step(mkt, acc, profile, force=payload.force)
        lab.put_account(acc)
        out[sid] = info
    return ok({
        "as_of": mkt.trade_date.isoformat() if mkt.trade_date else None,
        "results": out,
        "reset": bool(payload.reset),
    })


@router.post("/paper/reset")
def paper_reset(request: Request, payload: LabPaperRequest):
    """清空模拟盘账户。`strategy` 留空 = 全部清空。"""
    lab = get_lab()
    if payload.strategy:
        existed = lab.drop_account(payload.strategy)
        return ok({"cleared": 1 if existed else 0, "strategy": payload.strategy})
    return ok({"cleared": lab.reset()})


@router.get("/plans")
def all_plans(request: Request):
    """所有策略今日的计划卡，按策略分组。等价于 overview.plans 的轻量版。"""
    mkt = market()
    lab = get_lab()
    accounts = lab.accounts()
    groups = []
    for item in _roster():
        acc = accounts.get(item["id"])
        if not acc:
            continue
        plans = paper.ensure_order_state(acc.get("plans") or [],
                                         acc.get("positions") or [],
                                         acc.get("params") or {})
        groups.append({
            "strategy_id": item["id"],
            "strategy_name": item["name"],
            "generation": int(acc.get("generation") or 0),
            "last_run": acc.get("last_run"),
            "items": plans,
        })
    return ok({
        "as_of": mkt.trade_date.isoformat() if mkt.trade_date else None,
        "groups": groups,
        "total": sum(len(g["items"]) for g in groups),
    })


# ---------------------------------------------------------------- 实时盯盘
@router.get("/autopilot")
def autopilot_status(request: Request):
    """盘中盯盘 + 收盘复盘的最新状态。前端 30 秒轮询一次。"""
    from ..autopilot import get_pilot
    from alphaforge_engine import llm

    pilot = get_pilot()
    return ok({**pilot.status(), "llm_enabled": llm.enabled(), "llm": llm.status()})


@router.post("/llm/test")
def llm_test(request: Request):
    """验一下模型接入通不通，返回失败原因而不是静默降级。

    页面上「规则判断」有两种可能：没配 key，或者配了但调不通。不把失败原因
    透出来，用户填完 key 发现结论没变只会以为功能坏了。
    """
    from alphaforge_engine import llm

    result = llm.ping()
    return ok(result)


@router.post("/autopilot/toggle")
def autopilot_toggle(request: Request, payload: dict | None = None):
    """开/关实时盯盘。开了之后进程活着就一直在跑，重启后自动恢复。"""
    from ..autopilot import get_pilot

    pilot = get_pilot()
    want = bool((payload or {}).get("enabled", True))
    pilot.start() if want else pilot.stop()
    return ok(pilot.status())


@router.post("/autopilot/run")
def autopilot_run(request: Request, payload: dict | None = None):
    """手动触发一轮：`mode=intraday` 立刻盯一次盘，`mode=eod` 生成复盘日记。

    收盘任务会同步日线 + 进化，几十秒起步，所以放在后台线程里跑，
    接口立刻返回——前端看 GET /lab/autopilot 的 running 字段。
    """
    from ..autopilot import get_pilot

    pilot = get_pilot()
    mode = str((payload or {}).get("mode") or "intraday")
    if mode == "eod":
        force = bool((payload or {}).get("force"))
        try:
            pilot.eod_gate(force)
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        pilot.reset_eod()
        # 补跑要同步日线 + 跑两轮进化，几十秒到几分钟，不能同步等
        threading.Thread(target=pilot.run_eod, kwargs={"force": force},
                         daemon=True).start()
        return ok({"accepted": True, "mode": "eod"})
    doc = pilot.run_intraday()
    return ok({"accepted": True, "mode": "intraday", "watch": doc})


@router.get("/autopilot/history")
def autopilot_history(request: Request, limit: int = 30):
    """盘中分析历史，最新的在前。"""
    from ..autopilot import get_pilot

    rows = list(get_pilot().status().get("history") or [])
    return ok({"items": list(reversed(rows))[:max(1, min(limit, 60))]})


@router.get("/reviews")
def reviews(request: Request, limit: int = 30):
    """复盘日记：每个交易日一篇，最新的在前。

    和 `/autopilot` 里的 `review` 是同一份内容，区别只在**留多少**：
    那个字段每天都覆盖，只留最新一篇；这一页要看的是「这段时间是怎么想的、
    参数为什么改」。所以老的版本迁移过来时也要兼容——`reviews` 为空
    而 `review` 有值，说明是这次更新之前跑出来的，把它当成第一篇。
    """
    from ..autopilot import get_pilot

    state = get_pilot().status()
    rows = list(state.get("reviews") or [])
    if not rows and state.get("review"):
        rows = [state["review"]]
    limit = max(1, min(limit, 180))
    return ok({
        "items": rows[:limit],
        "total": len(rows),
        # 前端用它判断「今天这篇还没写」：写过日记的最后日期就是它
        "last_as_of": rows[0].get("as_of") if rows else None,
    })
