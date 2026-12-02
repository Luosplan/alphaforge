"""市场热点：板块强度、龙头、周期相位、炒作主线。

这个模块回答的是「今天在炒什么」，和选股/画像那种「哪只票好」是两回事：
前者看**横截面的共振**，后者看个股的质地。所以它不参与任何打分体系，
也不写库，纯粹是对当日横截面的一次解读。

四个问题，四种算法：

1. **板块** —— 涨幅、涨停家数、资金流、红盘占比、量能、持续性六项各做
   横截面百分位归一后加权。不做「涨幅第一就是最强」，因为单日暴涨的板块
   往往第二天就散伙，持续性单列出来才看得出是不是真行情。
2. **龙头** —— 直接读东财涨停板池，用连板数、封单资金、成交额、首封时间
   打分。这几项本地只能算出「谁涨停了」，算不出「几连板、封了多少钱」，
   而后者才是资金愿意给溢价的原因。
3. **周期** —— 用「位置 + 速度 + 加速度」判定四相位，不用「涨了多少天」
   这种拍脑袋阈值。20 日涨幅是位置，5 日涨幅是速度，两者之差是加速度。
4. **主线** —— 按同花顺的涨停原因聚类。本地词根表只能认「板块名」，而
   「生肖」「东字头」这类事件催生的炒作压根不在任何概念板块里，只在涨停
   原因里。归并与排序规则见 `_theme` / `_shape`。

行业与概念走两条数据路径（见 `Repo.industry_rank` / `Repo.concept_rank`），
但输出同一种形状，前端不必分叉。概念板块刚建库时没有历史，多窗口涨幅
会是 `None`，这里照实传下去，不补 0。
"""

from __future__ import annotations

import datetime as dt
import statistics
import time
from concurrent.futures import ThreadPoolExecutor

from alphaforge_core.market_session import is_live, session_state
from alphaforge_core.universe import board_of, pc

WINDOWS: tuple[int, ...] = (1, 3, 5, 10, 20)


def limit_band(code: str, name: str) -> float:
    """涨跌停幅度。与 `universe.pc` 的差别只有 ST 这一档：

    `pc` 把 ST 放在最前面无条件 5%，创业板的 ST 会被算成 5%（实际 20%）；
    反过来库里 `is_st` 也可能是过期的（摘帽后名字还是 *ST 之外的情况），
    所以这里按**名字**认 ST、按**代码前缀**认板块，两个来源互不覆盖。
    退市整理期的「XX退」名字里没有 ST，按主板 10% 走，正好对上。
    """
    board = board_of(code)
    if board == "北交所":
        return 0.30
    if board in ("创业板", "科创板"):
        return 0.20
    return 0.05 if name.replace("*", "").startswith("ST") else 0.10

# 涨停池盘中会变（炸板、新封），但变化不频繁。5 分钟够用，也避免
# 用户反复刷页面时把上游打爆。盘中对**今天**这一档要更快：炸板和新封
# 都发生在分钟级，5 分钟会让「刚封的龙头」迟迟不出现。
_POOL_TTL = 300.0
_POOL_LIVE_TTL = 30.0
_POOL_CACHE: dict[str, tuple[float, dict]] = {}

# 板块横截面与逐日序列跟窗口无关，只在同步换了交易日之后才变。缓存下来
# 之后切换 1/3/5/10/20 日只需重算排序（纯内存），不用再扫一遍全市场日线。
_PACK_TTL = 600.0
_PACK_CACHE: dict[str, tuple[float, dict]] = {}

_LINES_TTL = 300.0
_LINES_RETRY = 60.0
_LINES_CACHE: dict[str, tuple[float, dict, float]] = {}

PHASES = ("启动", "加速", "高潮", "退潮", "震荡")


# ---------------------------------------------------------------- 小工具
def _pct_rank(values: list[float | None]) -> list[float]:
    """横截面百分位 0–100。`None` 按中位（50）处理，不往下拉。

    不用 min-max 归一：一个极端值会把其余全压到 0 附近，榜单一夜之间
    变成「第一名和其他」。百分位对分布形状不敏感，稳定得多。
    """
    idx = [i for i, v in enumerate(values) if v is not None]
    out = [50.0] * len(values)
    if len(idx) < 2:
        return out
    ordered = sorted(idx, key=lambda i: values[i])          # type: ignore[arg-type,return-value]
    n = len(ordered)
    for pos, i in enumerate(ordered):
        out[i] = pos / (n - 1) * 100
    return out


def _safe(v: object, default: float = 0.0) -> float:
    try:
        return float(v)                                     # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


# 东财的行业名带「Ⅱ」「Ⅲ」后缀（`装修装饰Ⅱ`），涨停池的 `hybk` 不带
# （`装修装饰`）。不归一化的话两边的名字永远对不上，龙头挂不到板块上。
_ROMAN = ("Ⅱ", "Ⅲ", "Ⅰ", "II", "III", "I")


def _bare(name: str) -> str:
    out = (name or "").strip()
    for suf in _ROMAN:
        if out.endswith(suf):
            out = out[: -len(suf)]
            break
    return out.strip()


def _persist(pcts: list[float]) -> dict:
    """连续上涨天数 + 近期阳线占比。"""
    if not pcts:
        return {"streak": 0, "win_rate": 0.0}
    streak = 0
    for v in reversed(pcts):
        if v > 0:
            streak += 1
        else:
            break
    recent = pcts[-5:]
    return {
        "streak": streak,
        "win_rate": round(sum(1 for v in recent if v > 0) / len(recent) * 100, 1),
    }


def _phase(item: dict) -> str:
    """四相位判定：位置 + 速度 + 加速度 + 量能。

    全部用**相对强度**（跑赢同类的幅度）而不是绝对涨跌。这一条很关键：
    2026-11-18 全市场 4132 家下跌，题材板块清一色 -2% ~ -5%，用绝对跌幅
    判的话 143 个题材有 130 多个都是「退潮」，页面变成一片绿——可其中跌
    2% 的那个其实是当天最抗跌的方向。相对强度才分得出谁在退、谁在扛。

    「涨了几天」不是好判据——横盘五天和连涨五天完全不是一回事。用
    「近段相对强度相对长期相对强度的偏离」看加速度，能区分「刚开始」
    和「涨了很久还在涨」。
    """
    p1 = item.get("pct_1d")
    speed = item.get("rel_pct")
    if speed is None:
        speed = _safe(item.get("pct_5d"))
    pos = item.get("rel_20d")
    if pos is None:
        pos = _safe(item.get("pct_20d"))
    acc = speed - pos / 4 if pos else speed
    vol = _safe(item.get("volratio"), 1.0) or 1.0
    streak = item.get("streak") or 0

    if speed < -2.5 or (p1 is not None and p1 < -3 and speed < 0):
        return "退潮"
    if pos >= 8 and speed > 2.5 and vol > 1.15:
        return "高潮"
    if acc > 1.0 and streak >= 3:
        return "加速"
    if pos < 6 and speed > 0.5:
        return "启动"
    return "震荡"


# ---------------------------------------------------------------- 板块
def _score_sectors(items: list[dict], histories: dict[str, list[float]],
                   window: int) -> list[dict]:
    """给一组同类型板块打热度分。`items` 会被就地补充字段。"""
    key = f"pct_{window}d"
    for it in items:
        pcts = histories.get(it["name"]) or histories.get(it.get("code", "")) or []
        it.update(_persist(pcts))
        it["window_pct"] = it.get(key)
        # 概念刚建库时没有 20 日历史，用可得的更长窗口兜底，保证相位不瞎判
        if it.get("pct_20d") is None:
            for n in (10, 5, 3):
                if it.get(f"pct_{n}d") is not None:
                    it["pct_20d"] = it[f"pct_{n}d"]
                    break

    if not items:
        return items

    # 相对强度：板块涨幅减去同类板块的中位数。
    #
    # 这一层不是锦上添花。2026-11-18 那天上涨 1320 家、下跌 4132 家，权重
    # 护盘、小票普跌，题材板块**全部**是负的——第一名「猪肉」也只有 -0.6%。
    # 只看绝对涨幅，用户看到的是「今天没有热点」，但实际上 -0.6% 对 -3% 的
    # 中位数来说是 2.4 个点的逆势超额，那才是热点。所以排序用相对强度，
    # 展示仍然给绝对涨幅（用户对「涨了几个点」有直觉，对超额没有）。
    vals = [it.get("window_pct") for it in items if it.get("window_pct") is not None]
    med = statistics.median(vals) if vals else 0.0
    p20s = [it.get("pct_20d") for it in items if it.get("pct_20d") is not None]
    med20 = statistics.median(p20s) if p20s else 0.0
    # 必须先算完相对强度再判相位——`_phase` 读的就是 `rel_pct` / `rel_20d`，
    # 顺序反了它会拿到 None 退回绝对涨幅，于是普跌日全体判成退潮。
    for it in items:
        wp = it.get("window_pct")
        it["rel_pct"] = round(wp - med, 2) if wp is not None else None
        p20 = it.get("pct_20d")
        it["rel_20d"] = round(p20 - med20, 2) if p20 is not None else None
        it["phase"] = _phase(it)

    # 涨幅必须占主导。第一版给 0.30，结果一个 5 日跌 3.8% 的板块因为涨停
    # 家数多、资金流入大而排到第二——用户问的是「谁最强」，不是「谁最热闹」。
    # 涨停/资金这些是**佐证**，不能反客为主。
    parts = [
        (_pct_rank([it.get("rel_pct") for it in items]), 0.45),
        (_pct_rank([it.get("limit_up") for it in items]), 0.20),
        (_pct_rank([it.get("main_net") for it in items]), 0.15),
        (_pct_rank([it.get("adv_ratio") for it in items]), 0.10),
        (_pct_rank([it.get("volratio") for it in items]), 0.05),
        (_pct_rank([it.get("win_rate") for it in items]), 0.05),
    ]
    for i, it in enumerate(items):
        heat = sum(rank[i] * w for rank, w in parts)
        # 退潮的板块即使数据好看也不该排前面：它代表「行情已经走完」，
        # 追进去是接最后一棒。这里压 12 分，让它掉出前排但不至于消失。
        if it["phase"] == "退潮":
            heat -= 12
        it["heat"] = round(heat, 1)
    return items


def _board_pack(engine) -> dict:
    """板块横截面 + 逐日序列。热点页最贵的部分，与窗口无关。

    两次成分股聚合 + 两次逐日窗口函数，合计约 3.5 秒，而它们只在换过交易日
    之后才会变。缓存在进程内，之后切窗口只重算排序。

    返回的 items 会被 `_score_sectors` 就地改写（heat / phase / window_pct），
    所以缓存里存原样、每次取用时 `dict()` 复制一层，避免上一个窗口的
    `window_pct` 串到下一个窗口。
    """
    key = engine.repo.trade_date() or ""
    cached = _PACK_CACHE.get(key)
    if cached and time.time() - cached[0] < _PACK_TTL:
        return cached[1]

    repo = engine.repo
    payload = {
        "industry": repo.industry_rank(WINDOWS)["items"],
        "concept": repo.concept_rank(WINDOWS),
        # streak 与阳线占比只看尾部：连涨天数封顶 12 天就够，没必要扫 25 天
        "hist_ind": repo.industry_daily_pct(12),
        "hist_con": repo.concept_daily_pct(12),
        "breadth": repo.breadth(key or None),
    }
    _PACK_CACHE.clear()
    _PACK_CACHE[key] = (time.time(), payload)
    return payload


def _sectors(engine, window: int) -> dict:
    pack = _board_pack(engine)
    industry = _score_sectors([dict(it) for it in pack["industry"]],
                              pack["hist_ind"], window)
    concept = _score_sectors([dict(it) for it in pack["concept"]["items"]],
                             pack["hist_con"], window)

    # 两类各自归一化后再合并，避免「行业有涨停家数、概念没有」导致概念整体偏低
    for it in industry:
        it["kind"] = "industry"
    for it in concept:
        it["kind"] = "concept"
    merged = sorted(industry + concept, key=lambda x: x["heat"], reverse=True)
    return {
        "industry": sorted(industry, key=lambda x: x["heat"], reverse=True),
        "concept": sorted(concept, key=lambda x: x["heat"], reverse=True),
        "merged": merged,
        "concept_days": pack["concept"].get("days", 0),
        "breadth": pack["breadth"],
    }


# ---------------------------------------------------------------- 龙头
def _pool(engine, date: str) -> dict:
    """涨停/跌停池，带缓存与降级。

    缓存 TTL 分两档：**成功 5 分钟，失败 60 秒**。第一版不分档，失败结果
    也被记住 5 分钟，结果是上游一抖动，页面就要空五分钟才恢复——用户只会
    以为功能坏了。
    """
    now = time.time()
    cached = _POOL_CACHE.get(date)
    if cached:
        stamp, payload, ttl = cached
        if now - stamp < ttl:
            return payload

    from alphaforge_data.sources import eastmoney as em

    try:
        up = em.limit_up_pool(date)
    except Exception:                                        # noqa: BLE001
        up = []
    try:
        down = em.limit_down_pool(date)
    except Exception:                                        # noqa: BLE001
        down = []
    payload = {"date": date, "up": up, "down": down, "available": bool(up)}
    live_today = (
        date == dt.date.today().isoformat()
        and is_live(session_state(dt.datetime.now(), date))
    )
    ttl = _POOL_LIVE_TTL if live_today else _POOL_TTL
    _POOL_CACHE[date] = (now, payload, ttl if up else 60.0)
    return payload


def _leader_score(row: dict) -> float:
    """龙头分。连板数是硬通货，封单资金次之，首封时间早说明抢筹坚决。"""
    boards = row.get("boards") or 1
    seal = _safe(row.get("seal_fund"))
    amount = _safe(row.get("amount"))
    # 首封越早越好：09:25:00（集合竞价一字）到 14:57 之间线性衰减
    t = str(row.get("first_seal") or "15:00:00")
    try:
        hh, mm = int(t[0:2]), int(t[3:5])
        minutes = hh * 60 + mm
    except (ValueError, IndexError):
        minutes = 900
    speed = max(0.0, min(1.0, (900 - minutes) / 540))
    return (boards * 40
            + min(seal / 1e8, 10) * 2.5
            + min(amount / 1e8, 30) * 0.7
            + speed * 15
            - (row.get("broken") or 0) * 8)


def _local_boards(conn, code: str, date: str) -> int:
    """从日线回溯连板数：连续多少天涨幅达到该板块的涨停幅度。

    阈值用 `pc()` 而不是写死 10%——创业板和科创板是 20%，北交所 30%，
    ST 是 5%。写死的话，一只 10% 的创业板股票会被误判成涨停。
    """
    from alphaforge_core.universe import pc

    row = conn.execute("SELECT is_st FROM symbol WHERE code=?", (code,)).fetchone()
    limit = pc(code, bool(row[0]) if row else False) * 100
    rows = conn.execute(
        "SELECT d.close, p.close FROM daily d "
        "JOIN daily p ON p.code = d.code AND p.date = ("
        "  SELECT MAX(date) FROM daily WHERE code = d.code AND date < d.date) "
        "WHERE d.code = ? AND d.date <= ? AND p.close > 0 "
        "ORDER BY d.date DESC LIMIT 12", (code, date)).fetchall()
    boards = 0
    for close, prev in rows:
        if (close - prev) / prev * 100 >= limit - 0.5:
            boards += 1
        else:
            break
    return boards


def _leaders_local(engine, date: str, limit: int = 8) -> dict:
    """涨停池取不到时的本地兜底。

    `factor.limit_up` 是同步时按各板块规则算好的，可以直接信；连板数用
    日线回溯。**封单资金和炸板次数本地算不出来，就不给**——宁可少两列，
    也不要用别的数字顶上去冒充。
    """
    repo = engine.repo
    rows = repo.conn.execute(
        "SELECT f.code, s.name, f.change_pct, f.amount, f.industry, f.float_mv "
        "FROM factor f JOIN symbol s ON s.code = f.code "
        "WHERE f.trade_date = ? AND f.limit_up = 1", (date,)).fetchall()
    out: list[dict] = []
    for code, name, pct, amount, industry, fmv in rows:
        out.append({
            "code": code, "name": name, "price": 0.0,
            "change_pct": round(float(pct or 0), 2),
            "amount": float(amount or 0) * 1e8,     # factor.amount 是亿元
            "float_mv": round(float(fmv or 0), 2),
            "turnover": 0.0,
            "boards": _local_boards(repo.conn, code, date),
            "first_seal": "", "last_seal": "",
            "seal_fund": 0.0, "broken": 0,
            "industry": industry or "",
        })
    out.sort(key=lambda r: (r["boards"], r["amount"]), reverse=True)
    return {
        "date": date, "total": len(out), "top": out[:limit],
        "by_sector": {}, "broken_rate": 0.0,
        "max_boards": max((r["boards"] for r in out), default=0),
        "available": bool(out), "down_total": 0, "local": True,
    }


def _leaders(engine, sectors: list[dict], date: str, limit: int = 8,
             pool: dict | None = None) -> dict:
    pool = pool or _pool(engine, date)
    rows = pool["up"]
    if not rows:
        # 上游取不到就退回本地算法：涨停名单和连板数本地都有，只是缺
        # 封单资金和炸板次数。这比整块留空有用得多——用户要的是「谁在
        # 领涨」，那部分不依赖上游。
        local = _leaders_local(engine, date, limit)
        if local["top"]:
            return local
        # 形状必须和正常分支一致。少几个 key 不会立刻出错，但前端拿到的
        # `undefined` 会显示成 `—`，看起来像「今天没有最高板」而不是
        # 「取数失败」——两件事在页面上必须能分开。
        return {"date": date, "total": 0, "top": [], "by_sector": {},
                "broken_rate": 0.0, "max_boards": 0, "available": False,
                "down_total": len(pool["down"])}

    scored = sorted(rows, key=_leader_score, reverse=True)
    broken = sum(1 for r in rows if r.get("broken"))
    # 用归一化后的名字建索引，两边才能对上（见 `_bare`）
    bare = {_bare(s["name"]): s["name"] for s in sectors}
    for r in scored:
        r["score"] = round(_leader_score(r), 1)

    # 板块 → 该板块内封板最硬的那只。用涨停池自带的行业名对齐，
    # 概念板块没有成分股映射，不做强行归属（宁可少挂，不要挂错）。
    by_sector: dict[str, list[dict]] = {}
    for r in scored:
        key = bare.get(_bare(r.get("industry") or ""))
        if key:
            by_sector.setdefault(key, []).append(r)

    return {
        "date": date,
        "total": len(rows),
        "top": scored[:limit],
        "by_sector": {k: v[:3] for k, v in by_sector.items()},
        "broken_rate": round(broken / len(rows) * 100, 1),
        "max_boards": max((r.get("boards") or 1) for r in rows),
        "available": True,
        "down_total": len(pool["down"]),
    }


# ---------------------------------------------------------------- 主线
#
# 涨停原因的关键词串是同花顺按「今天为什么涨」写的，同一条主线在它那里会被
# 拆成许多细分标签：「人形机器人」「具身智能」「工业机器人」「物理AI」其实
# 是同一件事，不合并的话榜单会被同一批票拆成五条。表里没有的新词**不丢弃、
# 原样成一条线**——「马字辈」「东方系」这类事件型炒作永远等不到人来配表，
# 也正是本地词根表当年最认不出来的那类。
_THEME_ALIASES: dict[str, tuple[str, ...]] = {
    "机器人": ("机器人", "具身", "灵巧手", "减速器", "丝杠", "伺服", "物理AI"),
    "算力": ("算力", "数据中心", "AIDC", "IDC", "智算", "液冷", "服务器"),
    "光模块": ("CPO", "光模块", "光通信", "光芯片", "铜连接", "光纤"),
    "半导体": ("半导体", "芯片", "存储", "光刻", "先进封装", "晶圆", "EDA",
               "碳化硅", "封测", "HBM"),
    "PCB": ("PCB", "覆铜板", "线路板"),
    "华为链": ("华为", "昇腾", "鸿蒙", "欧拉", "星闪"),
    "AI应用": ("AI", "大模型", "智能体", "AIGC", "多模态", "传媒", "游戏", "短剧"),
    "新能源": ("锂电", "固态电池", "储能", "光伏", "风电", "钠电", "氢能", "逆变器"),
    "军工": ("军工", "航天", "卫星", "低空", "无人机", "导弹", "雷达"),
    "医药": ("创新药", "减肥药", "CRO", "医疗器械", "中药", "疫苗", "脑机"),
    "消费": ("白酒", "食品", "饮料", "零售", "免税", "旅游", "纺织", "调味", "餐饮"),
    "地产链": ("地产", "建材", "家居", "装修", "物业", "水泥", "钢铁"),
    "金融": ("券商", "银行", "保险", "多元金融", "参股", "金融"),
    "资源": ("稀土", "黄金", "铜", "铝", "锂矿", "钴", "镍", "煤炭", "石油",
             "天然气", "磷", "氟", "钨", "锑"),
    "国改": ("国企改革", "中特估", "破净", "市值管理", "央企", "国资"),
    "汽车": ("汽车", "智能驾驶", "车路云", "一体化压铸", "零部件"),
    "数据要素": ("数据要素", "信创", "网络安全", "数字经济", "国产软件"),
    "电力": ("电力", "核电", "水电", "电网", "虚拟电厂", "核聚变"),
    "重组": ("并购", "重组", "资产注入", "借壳", "易主", "控制权变更"),
}

# 这些不是「在炒什么」的答案：公司行为、财务指标、资质标签。留着会把榜单
# 塞满「回购」「股权激励」「中报预增」——它们是涨停的附带说明，不是题材。
_THEME_STOP: tuple[str, ...] = (
    "回购", "增持", "减持", "股权激励", "员工持股",
    "预增", "预盈", "扭亏", "业绩快报", "中报", "季报",
    "摘帽", "解禁", "定增", "分红", "送转", "专精特新", "小巨人", "次新股",
)


def _theme(keyword: str) -> str | None:
    """原因关键词 → 主线名。命中别名就归类，没命中原样成线，是停用词就丢弃。"""
    for name, words in _THEME_ALIASES.items():
        if any(w in keyword for w in words):
            return name
    if any(w in keyword for w in _THEME_STOP):
        return None
    return keyword


def _shape(stocks: list[dict], texts: dict[str, list[str]]) -> list[dict]:
    """按涨停原因聚合题材，每个题材给催化 + 3 只龙头。

    `reason_type` 是一只票今天涨停的几条理由，**按重要性降序**，最后那两条
    往往是附带属性（「股权激励」「合肥国资」）。所以只取前两条：取全量的话
    一只半导体票会因为末尾的「央企」被算进国改，国改桶凭空多出二十家。

    龙头按「板数 → 首封时间」排：封板早比封板晚硬，同样两连板，09:25 一字
    和 14:50 尾盘偷袭是两回事。
    """
    buckets: dict[str, dict[str, dict]] = {}
    for s in stocks:
        for raw in s["reason"].split("+")[:2]:
            name = _theme(raw.strip())
            if name:
                buckets.setdefault(name, {})[s["code"]] = s

    rows: list[dict] = []
    for name, group in buckets.items():
        if len(group) < 2:            # 一只票独有的词是公司自己的事，不是题材
            continue
        picks = sorted(group.values(),
                       key=lambda s: (-s["boards"], s["first_seal"] or "15:00"))
        reasons: list[str] = []
        for s in picks:
            reasons = texts.get(s["code"].split(".")[0]) or []
            if reasons:
                break
        rows.append({
            "name": name,
            "count": len(picks),
            "continuous": sum(1 for s in picks if s["boards"] >= 2),
            "boards": picks[0]["boards"],
            "high": picks[0]["high"],
            "reasons": reasons[:2],
            "leaders": [
                {"code": s["code"], "name": s["name"], "boards": s["boards"],
                 "high": s["high"], "change_pct": s["change_pct"],
                 "reason": s["reason"]}
                for s in picks[:3]
            ],
        })
    # 按涨停家数排，板数只在并列时定先后。这里不做「板数加权」：11 家 4 板
    # 压过 15 家首板，用户会觉得排序坏了；高度已经在每张卡上单独写着。
    rows.sort(key=lambda r: (r["count"], r["boards"]), reverse=True)
    return rows


def lines(engine, limit: int = 8) -> dict:
    """今日炒作主线：按涨停原因聚合的题材 + 催化 + 3 只龙头。

    判定口径与板块榜不同：这里只统计**今天有涨停**的票——一个没有涨停的
    板块，无论涨幅多少都不算「在炒」。而且归类的依据是「为什么涨」而不是
    「属于哪个概念板块」：后者是历史标签，会把做 PCB 的票算进「比亚迪概念」。

    日期优先取今天而不是库里的 `trade_date`：盘中库还停在上一个交易日，
    而用户问的是「现在在炒什么」。
    """
    today = dt.date.today()
    last = engine.repo.trade_date()
    days: list[str] = []
    if today.weekday() < 5 and today.isoformat() != last:
        days.append(today.isoformat())
    if last:
        days.append(last)

    from alphaforge_data.sources import ths

    for date in days:
        cached = _LINES_CACHE.get(date)
        if cached:
            stamp, payload, ttl = cached
            if time.time() - stamp < ttl:
                return {**payload, "items": payload["items"][:limit]}
        try:
            # 名单与催化在两条接口上，并发取：串行要多等一整秒
            with ThreadPoolExecutor(max_workers=2) as ex:
                pool_f = ex.submit(ths.limit_up_pool, date)
                text_f = ex.submit(ths.reason_texts, date)
                stocks = pool_f.result()
                texts = text_f.result()
        except Exception:                                    # noqa: BLE001
            stocks, texts = [], {}
        if not stocks:
            payload = {"date": date, "available": False, "items": []}
            # 上游抖动只关一分钟：记住五分钟会让页面空到用户以为功能坏了
            _LINES_CACHE[date] = (time.time(), payload, _LINES_RETRY)
            continue
        payload = {"date": date, "available": True, "total": len(stocks),
                   "items": _shape(stocks, texts)}
        _LINES_CACHE[date] = (time.time(), payload, _LINES_TTL)
        return {**payload, "items": payload["items"][:limit]}
    return {"date": last, "available": False, "items": []}


# ---------------------------------------------------------------- 盘中实时
#
# 盘中板块榜**完全自算**：全市场实时网格 + 板块成员表，零上游请求。
#
# 为什么不用上游板块榜：东财 `push2` 的 clist 连发 8 次就整机拉黑（实测确实
# 会挂掉并持续返回断连），新浪的板块榜是另一套分类（49 个粗行业）；而本地
# `industry_rank` / `concept_rank` 聚合的是 `daily`，那表按设计只在收盘后
# 写入。三条路里只有自算能同时做到「实时」「分类与本地一致」「不依赖上游」。

_MEMBER_CACHE: dict[str, tuple[str, list[str]]] | None = None
# 窗口基准价：{窗口天数: {代码: 该窗口起点的收盘价}}，按最新日线日期缓存。
# 盘中要多窗口就必须有「N 个交易日前的收盘价」，而板块历史（sector_daily）
# 还是空的——从个股日线自己算，比等板块逐日累积快得多。
_BASE_CACHE: dict[str, dict[int, dict[str, float]]] = {}
_BASE_MAX = max(WINDOWS)


def _members(engine) -> dict[str, tuple[str, list[str]]]:
    """概念 → (名称, 成分股)。静态数据，进程内只读一次。"""
    global _MEMBER_CACHE
    if _MEMBER_CACHE is not None:
        return _MEMBER_CACHE
    rows = engine.repo.conn.execute(
        "SELECT s.code, s.name, m.code FROM sector s "
        "JOIN sector_member m ON m.sector_code = s.code "
        "WHERE s.kind = 'concept' ORDER BY s.code"
    ).fetchall()
    bag: dict[str, tuple[str, list[str]]] = {}
    for code, name, stock in rows:
        bag.setdefault(code, (name, []))[1].append(stock)
    _MEMBER_CACHE = bag
    return bag


def _base_closes(engine) -> dict[int, dict[str, float]]:
    """各窗口起点收盘价。`{1: {code: 昨收}, 3: {...}, 5: ..., 10: ..., 20: ...}`。

    基准取「今天之前的第 N 个交易日」：N=1 就是昨收，N=5 是五个交易日前。
    盘中最后那根日线还没写，所以起点只能是已收盘的交易日，当日涨幅用实时价
    补——这正是「近 N 日含今日实时」的口径。
    """
    dates = [r[0] for r in engine.repo.conn.execute(
        "SELECT DISTINCT date FROM daily ORDER BY date DESC LIMIT ?", (_BASE_MAX,)
    ).fetchall()]
    key = dates[0] if dates else ""
    cached = _BASE_CACHE.get(key)
    if cached is not None:
        return cached
    if not dates:
        return {}

    by_date: dict[str, dict[str, float]] = {}
    for date, code, close in engine.repo.conn.execute(
        "SELECT date, code, close FROM daily WHERE date >= ? AND close > 0",
        (dates[-1],),
    ):
        by_date.setdefault(date, {})[code] = float(close)
    out = {w: by_date.get(dates[w - 1], {}) for w in WINDOWS if w <= len(dates)}
    _BASE_CACHE.clear()
    _BASE_CACHE[key] = out
    return out


def _sector_rows(groups: dict[str, tuple[str, list[str]]],
                 quotes: dict[str, dict], kind: str, window: int = 1,
                 bases: dict[int, dict[str, float]] | None = None) -> list[dict]:
    """按成分股聚合成板块横截面。

    涨幅按**流通市值加权**：等权会被一两只小票带飞（9 只的「航天装备」里
    有一只涨停就 +11%），加权才对得上「这个行业整体涨了多少」的直觉。

    多窗口用「实时价 / N 个交易日前收盘价」逐票算，再按市值加权——板块级
    历史是空的，个股日线是齐的。
    """
    base = (bases or {}).get(window) or {}
    out: list[dict] = []
    for code, (name, stocks) in groups.items():
        wsum = weight = 0.0
        up = limit_up = total = 0
        lead, lead_pct = "", -99.0
        for c in stocks:
            row = quotes.get(c)
            if not row:
                continue
            pct = float(row.get("change_pct") or 0)
            if window > 1:
                start = base.get(c)
                price = float(row.get("price") or 0)
                if not start or price <= 0:
                    continue
                pct = (price / start - 1) * 100
            # 新股首日没有涨跌幅限制（+283% 这种），留在横截面里会把整个
            # 板块的涨幅抬到失真，直接不计入
            band = limit_band(c, row.get("name") or "")
            if abs(float(row.get("change_pct") or 0)) > band * 100 + 1:
                continue
            w = float(row.get("float_mv") or 0) or float(row.get("amount") or 0)
            if w <= 0:
                continue
            wsum += pct * w
            weight += w
            total += 1
            if pct > 0:
                up += 1
            if pct >= band * 100 - 0.3:
                limit_up += 1
            if pct > lead_pct:
                lead_pct, lead = pct, row.get("name") or ""
        if not total:
            continue
        out.append({
            "code": code,
            "name": name,
            "kind": kind,
            "window_pct": round(wsum / weight, 2) if weight else 0.0,
            "pct_1d": round(wsum / weight, 2) if weight else 0.0,
            f"pct_{window}d": round(wsum / weight, 2) if weight else 0.0,
            "main_net": None,
            "limit_up": limit_up,
            "up": up,
            "count": total,
            "adv_ratio": round(up / total * 100, 1),
            "lead": lead,
            "lead_pct": round(lead_pct, 2) if lead_pct > -99 else 0.0,
            "volratio": None,
            "streak": 0,
            "win_rate": 0.0,
            "approx": True,
        })
    return out


def _live_heat(items: list[dict]) -> list[dict]:
    """盘中热度 = 当日涨幅的横截面分位。

    不做加权合成：盘中问的就是「今天谁最强」，而涨停家数、红盘占比这两项
    一旦参与打分，301 个板块里 1.5 个百分位的差距就能翻转排名——「卫星导航
    +4.1%、0 家涨停」会被压到「物联网 +1.4%、3 家涨停」下面。它们是并列时
    的次序依据（见 `_live_boards` 的排序键），不是权重。
    """
    rank = _pct_rank([it["window_pct"] for it in items])
    vals = [it["window_pct"] for it in items]
    med = statistics.median(vals) if vals else 0.0
    for i, it in enumerate(items):
        # 超额仍给：普跌日里「跌 2% 但跑赢 3%」才是信息，这一层盘中同样成立
        it["rel_pct"] = round(it["window_pct"] - med, 2)
        it["heat"] = round(rank[i], 1)
        # 相位要历史（位置/速度/加速度），盘中不判；前端显示「—」
        it["phase"] = None
    return items


def _live_boards(engine, window: int) -> dict:
    from . import livegrid

    quotes = livegrid.rows()
    if not quotes:
        smap = engine.repo.symbol_map()
        livegrid.ensure(list(smap), smap)
        livegrid.refresh(force=True)
        quotes = livegrid.rows()

    by_ind: dict[str, tuple[str, list[str]]] = {}
    for code, row in quotes.items():
        ind = row.get("industry") or ""
        if ind:
            by_ind.setdefault(ind, (ind, []))[1].append(code)

    bases = _base_closes(engine) if window > 1 else None
    industry = _sector_rows(by_ind, quotes, "industry", window, bases)
    concept = _sector_rows(_members(engine), quotes, "concept", window, bases)
    merged = _live_heat(industry + concept)
    merged.sort(key=lambda x: (-x["heat"], -x["limit_up"], -x["adv_ratio"]))
    today = dt.date.today().isoformat()
    return {
        "industry": sorted(industry, key=lambda x: x["heat"], reverse=True),
        "concept": sorted(concept, key=lambda x: x["heat"], reverse=True),
        "merged": merged,
        "pool": _pool(engine, today),
    }


def live_breadth(quotes: dict[str, dict]) -> dict:
    """盘中宽度直接用网格算，不读 `snapshot`。

    `Repo.market_breadth` 是按 ±9.8% 粗判涨跌停的（文档里也写了「宁可少算」），
    盘中拿它当涨跌停家数，ST 的 5%、双创的 20% 全部错位，页面会跟异动页对不上。
    这里改成「实时价 == 涨跌停价」，与 `anomaly._grid_limit_down` 同一口径。
    """
    up = down = flat = limit_up = limit_down = 0
    amount = 0.0
    pcts: list[float] = []
    for code, row in quotes.items():
        chg = float(row.get("change_pct") or 0)
        amount += float(row.get("amount") or 0)
        pcts.append(chg)
        if chg > 0:
            up += 1
        elif chg < 0:
            down += 1
        else:
            flat += 1
        prev = float(row.get("prev_close") or 0)
        price = float(row.get("price") or 0)
        if prev <= 0 or price <= 0:
            continue
        band = limit_band(code, row.get("name") or "")
        if abs(price - round(prev * (1 + band), 2)) <= 0.011:
            limit_up += 1
        elif abs(price - round(prev * (1 - band), 2)) <= 0.011:
            limit_down += 1
    pcts.sort()
    return {
        "up": up, "down": down, "flat": flat,
        "limit_up": limit_up, "limit_down": limit_down,
        "median_pct": round(pcts[len(pcts) // 2], 2) if pcts else 0.0,
        "amount": round(amount / 1e8, 1),
        "total": len(quotes),
    }


def _build_live(engine, window: int, limit: int) -> dict:
    today = dt.date.today().isoformat()
    pack = _live_boards(engine, window)
    leaders = _leaders(engine, pack["merged"], today, limit=8, pool=pack["pool"])
    for it in pack["merged"][:limit * 2]:
        hit = leaders["by_sector"].get(it["name"])
        if hit:
            it["leaders"] = [{"name": r["name"], "code": r["code"],
                              "boards": r["boards"], "seal_fund": r["seal_fund"]}
                             for r in hit]
    from . import livegrid

    breadth = live_breadth(livegrid.rows()) or engine.repo.market_breadth()
    return {
        "trade_date": today,
        "window": window,
        "live": True,
        "as_of": dt.datetime.now().strftime("%H:%M:%S"),
        "sectors": pack["merged"][:limit],
        "industry": pack["industry"][:limit],
        "concept": pack["concept"][:limit],
        "concept_days": None,
        "leaders": leaders,
        "breadth": {
            "up": breadth.get("up"), "down": breadth.get("down"),
            "limit_up": breadth.get("limit_up"),
            "limit_down": breadth.get("limit_down"),
            "amount": breadth.get("amount"),
        },
    }


# ---------------------------------------------------------------- 对外
def build(engine, window: int = 5, limit: int = 12) -> dict:
    """热点总览。`window` 取 `WINDOWS` 里的值。

    不含炒作主线（`lines`）：那块有自己的接口，前端先渲染它、后等这里，
    合在一起会让首屏多等一次上游请求。
    """
    if window not in WINDOWS:
        window = 5
    if is_live(session_state(dt.datetime.now(), dt.date.today().isoformat())):
        return _build_live(engine, window, limit)

    repo = engine.repo
    date = repo.trade_date()
    if not date:
        return {"trade_date": None, "window": window, "sectors": [],
                "industry": [], "concept": [], "leaders": {},
                "advice": "还没有同步数据"}

    # 涨停池要一次上游请求，与本地 SQL 重叠着跑：SQL 走主线程，避免 sqlite 跨线程。
    with ThreadPoolExecutor(max_workers=1) as ex:
        pool_f = ex.submit(_pool, engine, date)
        pack = _sectors(engine, window)
        pool = pool_f.result()
    leaders = _leaders(engine, pack["merged"], date, limit=8, pool=pool)

    # 给前排板块挂上它的龙头股
    for it in pack["merged"][:limit * 2]:
        hit = leaders["by_sector"].get(it["name"])
        if hit:
            it["leaders"] = [{"name": r["name"], "code": r["code"],
                              "boards": r["boards"], "seal_fund": r["seal_fund"]}
                             for r in hit]
    breadth = pack["breadth"]

    return {
        "trade_date": date,
        "window": window,
        "live": False,
        "as_of": None,
        "sectors": pack["merged"][:limit],
        "industry": pack["industry"][:limit],
        "concept": pack["concept"][:limit],
        "concept_days": pack["concept_days"],
        "leaders": leaders,
        "breadth": {
            "up": breadth.get("up"), "down": breadth.get("down"),
            "limit_up": breadth.get("limit_up"),
            "limit_down": breadth.get("limit_down"),
            "amount": breadth.get("amount"),
        },
    }
