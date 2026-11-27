# AlphaForge 阿尔法熔炉

个人量化交易工作台。以 **区间化信号** 为核心差异点：不输出「买/卖点」，而是输出可分批执行的
**建仓区 / 加仓区 / 止损区 / 目标区**，并附带仓位、赔率与失效条件。

- 需求来源：`SRS-AlphaForge-v1.1.md`（14 个模块 / 193 条功能 / P0–P3 分级）
- 当前版本：`0.7.0`
- 数据性质：**全 A 股 5578 只真实行情**（新浪 / 腾讯 / 东方财富公开接口），本地 SQLite 落库，断网可回放
- 免责：本项目为个人研究工具，不构成投资建议

---

## 1. 技术栈

| 层 | 选型 | 说明 |
| --- | --- | --- |
| 语言 | Python 3.11+ / TypeScript 5.6 | 后端零重依赖，前端 strict 类型 |
| 后端框架 | FastAPI + Pydantic v2 | 自动 OpenAPI，统一 `Envelope` 响应体 |
| 计算引擎 | 纯标准库（`math` / `bisect` / `statistics`） | 不引入 pandas / numpy，冷启动 < 1s |
| 前端框架 | Vue 3.5 `<script setup>` | 组合式 API，全量 TS |
| 构建 | Vite 5 | `@` 别名、`/api` 代理、vendor 分包 |
| UI | Element Plus 2.8 | 仅取基础控件，样式由自有设计令牌接管 |
| 状态 | Pinia 2 | 单 store + `device` 断点状态 |
| 图表 | ECharts 5 | canvas 渲染，`ResizeObserver` 自动 resize |
| 行情库 | SQLite（WAL） | `data/alphaforge.db`，11 张表，因子宽表落盘 |
| 用户数据 | JSON 文件 + 原子写入 | `data/store.json`，`os.replace` 保证不写半截 |

### 为什么不用 pandas

指标与绩效全部是纯函数，窗口固定；省掉 200MB+ 的科学计算栈后，
Docker 镜像从 ~900MB 降到 ~180MB，也避免二进制 wheel 与 Python 版本绑定。
5000+ 标的的横截面重活由 SQLite 的因子宽表承接，不需要 DataFrame。

### 真实行情数据

三源分工，按「哪个接口真的能连续跑完 1.1 万次请求」来定：

| 数据                  | 来源                                       | 频率             |
| ------------------- | ---------------------------------------- | -------------- |
| 全 A 名单 / 横截面快照      | 新浪 `Market_Center`                       | 每次同步           |
| 个股与指数日线（520 根，不复权）  | 新浪 `CN_MarketData.getKLineData`          | 增量按缺口补根数       |
| 个股日频资金流（主力 / 超大单）   | 新浪 `MoneyFlow`                           | 增量按缺口补天数       |
| ROE + 东财二级行业        | 东财 `datacenter` `RPT_LICO_FN_CPD`        | 新股补行业，否则 7 天一次 |
| 分红送配（复权因子 + 股息率）    | 东财 `datacenter` `RPT_SHAREBONUS_DET`     | 事件落库，每日增量 7 天  |
| 指数成分股               | 东财 `datacenter` `RPT_INDEX_TS_COMPONENT` | 每次同步           |
| **实时报价（个股 + 指数）**   | **新浪** `hq.sinajs.cn` **批量**             | **盘中 3 秒**     |
| **当日分时（逐分钟 + 均价线）** | **新浪** `CN_MinlineService`               | **盘中 20 秒**    |

复权不用比例近似，而是**由分红送配精确推算**：

```
除权参考价 = (除权前收盘 − 每股派息) / (1 + 送转比例)
该日之前的价格 × (参考价 / 除权前收盘)
```

库里只存不复权原始价 + `adj` 因子，`qfq = raw × adj`、`hfq = raw × adj / adj[-1]`，
换复权口径不需要重算历史。详见 [ADR 0006](docs/adr/0006-real-market-data.md)。

**实时与批次是两条独立的路**，不要混用：`hq.sinajs.cn` 一次问十几只、1 秒级刷新；
`Market_Center` 一次拍平全市场、要翻 56 页。实时只覆盖「当前标的 + 自选 + 7 大指数」，
涨跌幅榜、市场温度这类需要全市场同一时刻截面的指标仍是同步批次口径。详见
[ADR 0007](docs/adr/0007-realtime-quotes.md)。

---

## 2. 目录结构

```
alphaforge/
├── packages/
│   ├── core/                       # 共享领域层（禁止依赖上层）
│   │   └── alphaforge_core/
│   │       ├── constants.py        # 枚举、风控限额、交易成本
│   │       ├── universe.py         # 交易所 / 板块 / 涨跌停板幅（纯函数，无数据）
│   │       ├── fields.py           # 34 个选股字段 + 中文同义词表（AI 选股的词典）
│   │       ├── indicators.py       # SMA/EMA/MACD/RSI/KDJ/BOLL/ATR（纯函数）
│   │       ├── metrics.py          # 年化/回撤/夏普/索提诺/卡玛/月度矩阵
│   │       └── schemas.py          # Envelope / Bar / Quote / Zone / PlanCard …
│   ├── data/                       # 数据层（只依赖 core，不认识业务）
│   │   └── alphaforge_data/
│   │       ├── schema.py           # 11 张表 DDL + 34 列因子清单
│   │       ├── db.py               # 连接池（线程本地）、WAL、meta
│   │       ├── sources/            # base（限速/重试/解压）/ sina / tencent / eastmoney
│   │       ├── factors.py          # 一只票 → 一行 34 因子
│   │       ├── repo.py             # engine 的唯一数据入口
│   │       ├── sync.py             # 8 步编排：名单/财报/分红/日线/资金流/指数/因子/板块
│   │       └── cli.py              # sync / status / query
│   ├── engine/                     # 计算引擎（只依赖 core + data）
│   │   └── alphaforge_engine/
│   │       ├── market.py           # 行情读取、多周期、复权、榜单、板块资金
│   │       ├── factor_board.py     # 读因子宽表（一次读完，条件与加权共用）
│   │       ├── conditions.py       # 条件归一化 + 匹配 + 中文标签生成
│   │       ├── nlquery.py          # 自然语言解析（规则为主）
│   │       ├── llm.py              # 模型兜底解析（配了 key 才启用）
│   │       ├── selector.py         # 三态执行：多因子 / 条件 / 混合 + 行业分散
│   │       ├── panorama.py         # 7 大指数走势 + 市场温度 0–100
│   │       ├── signal.py           # 区间计划卡生成（ATR + 布林 + 分批 + R:R）
│   │       ├── portfolio.py        # 持仓、净值曲线、基准、风控校验、成交统计
│   │       ├── backtest.py         # 回测内核：面板 + 次日开盘撮合 + ATR 止盈止损
│   │       ├── harness.py          # 策略自进化（遗传搜索 + 样本外验证）
│   │       ├── paper.py            # 模拟盘：逐日推进、每条策略一个独立账户
│   │       └── journal.py          # 复盘经验库：每日 md、归因、滚动经验、模型复核
│   ├── api/                        # HTTP 网关（可依赖 core + data + engine）
│   │   └── alphaforge_api/
│   │       ├── main.py             # FastAPI 入口 + 登录守卫 + SPA 静态托管
│   │       ├── auth.py             # 单用户登录：PBKDF2 密码、会话表、路径白名单
│   │       ├── store.py            # JSON 持久化（原子写入）
│   │       ├── lab_store.py        # 实验室产物：模拟账户 / 回测 / 进化（可重算，与 store 分开）
│   │       ├── deps.py             # 单例注入
│   │       └── routers/            # auth / system / market / watchlist / portfolio
│   │                               # select / signal / overview / lab / data / journal
│   └── web/                        # 前端（只经 HTTP 访问后端）
│       └── src/
│           ├── styles/main.css     # 设计令牌 + 原子类 + Element 覆盖
│           ├── constants/nav.ts    # 导航单一数据源（顶部 + 底部共用）
│           ├── layouts/            # AppShell / SideBar / TopBar / BottomNav
│           ├── views/              # Login / Overview / Market / Screener / Signals
│           │                       # Portfolio / Lab / Journal（日记 + 经验库）
│           ├── components/         # KLineChart / TimeShareChart / EquityChart
│           │                       # ZoneLadder / PlanCardItem / FactorBars / MetricCard
│           │                       # MarketPanorama / MarketGauge / Sparkline / IndexDrawer
│           │                       # DataStatusBar / ConditionBuilder / StrategyEditor
│           │                       # GlobalSearch / SettingsDrawer
│           ├── composables/        # useEChart / useBreakpoint / useLiveQuotes
│           ├── api/                # axios 封装（401 广播）+ 端点聚合
│           ├── stores/             # app（断点 + 全局行情）/ auth（登录态）
│           └── utils/              # format（金额 / 涨跌色）/ error（错误文案提取）
├── data/alphaforge.db              # 行情库（SQLite，可复制备份）
├── data/store.json                 # 运行期持久化（自选、持仓、成交流水）
├── data/lab.json                   # 实验室产物（模拟账户 / 回测 / 进化，可删可重算）
├── data/journal/                   # 复盘经验库（daily md + LESSONS.md，可重算）
├── data/auth.json                  # 登录凭证与会话（删掉即恢复默认密码）
├── scripts/                        # 截图与布局审计（playwright-core）
├── docs/adr/                       # 架构决策记录
├── deploy/                         # Dockerfile + docker-compose.yml
├── Makefile                        # install / dev / serve / sync / check / audit / docker
└── .env.example                    # 全部环境变量及默认值
```

### 架构硬约束

```
core  ←  data  ←  engine  ←  api  →  web
```

- `core` **不得** import `data` / `engine` / `api` / `web`
- `data` **只能** import `core`：只负责抓取、落库、算因子，不认识任何业务概念
- `engine` **只能** import `core` + `data`：不再自己造数据，全部经 `repo` 读库
- `api` 可 import 三者；`web` **只能**通过 HTTP 访问
- 理由：`core` 可被回测、离线批处理、CLI 独立复用；数据层与传输层都解耦后，
换数据源不需要动计算代码，换协议不需要动计算代码

以上四条由 `make layers` 做静态校验（`scripts/check_layers.py`，纯标准库 AST，
不引入额外依赖）。除分层矩阵外还强制两条：`core` 不得出现 `sqlite3` / `urllib` /
`http` / `os` / `pathlib` 等 I/O 模块（纯计算内核才能脱离数据库单测），且 `core`
唯一的第三方依赖只允许 `pydantic`。函数体内藏着的延迟 import 同样会被扫出来。

---

## 3. 各模块实现范围

对应 SRS 的 14 个模块，当前实现状态：

| SRS 模块 | 实现位置 | 状态 | 说明 |
| --- | --- | --- | --- |
| M01 行情展示 | `engine/market.py` + `panorama.py` + `MarketView` | ✅ P0 完成 | 分时 / 日 / 周 / 月 / 60 分，前复权 / 后复权 / 不复权，MA / BOLL / MACD / KDJ；顶部市场全景（温度 + 宽度 + 7 大指数） |
| M02 自选股管理 | `routers/watchlist.py` + `MarketView` | ✅ P0 完成 | 多分组、增删、点击切换主图 |
| M03 持仓跟踪 | `engine/portfolio.py` + `PortfolioView` | ✅ P0 完成 | 来源为实验室各策略账户的成交：加权成本、可卖数量、浮盈、权重、策略归属、待成交委托 |
| M04 成交记录 | `routers/portfolio.py` | ✅ P0 完成 | 计划卡挂单 → 次日开盘成交 → 账本记账；不做手工录入，页面上每笔都能对上计划卡 |
| M05 多因子选股 | `engine/selector.py` + `ScreenerView` | ✅ P0 完成 | 三模式（多因子 / AI 问股 / 条件筛选）、34 个字段、策略 CRUD、Z-score 加权、行业分散 |
| M06 区间计划卡 | `engine/signal.py` + `SignalsView` | ✅ P0 完成 | 候选取自选股 Top-N（不再写死名单）、ATR + 布林合成四区、4:3:3 分批、R:R、置信度、失效条件、可移除/恢复 |
| M07 事前风控 | `portfolio.check_plan` | ✅ P0 完成 | 单票 15% / 行业 30% / 总仓 90% / 单笔风险 1% |
| M08 绩效分析 | `core/metrics.py` + `PortfolioView` | ✅ P1 完成 | 年化、波动、回撤、夏普、索提诺、卡玛、回撤持续天数 |
| M09 净值曲线 | `portfolio.equity_curve` | ✅ P1 完成 | 按建仓日回放，与「市值 − 成本」口径对齐；归一化对比沪深 300 |
| M10 板块资金 | `market.sector_flow` / `stock_flow` | ✅ P1 完成 | 近似口径（超大单 + 大单），日 / 5 / 10 / 20 日 |
| M11 全局搜索 | `market.search` + `GlobalSearch.vue` | ✅ P1 完成 | 代码 / 名称 / 拼音首字母 / 全拼 / 行业，相关度排序，⌘K 唤起 |
| M12 消息与告警 | `OverviewView` 风控提示区 | 🟡 P2 简化 | 仅页面内提示，无推送通道 |
| M13 回测 | `engine/backtest.py` + `LabView` | ✅ P1 完成 | 250 日面板重放、次日开盘成交、ATR 三档止盈止损、净值/交易/持仓明细；口径见「实验室」一节 |
| M14 多账户 | `routers/system.py` + `SettingsDrawer.vue` | 🟡 P2 部分 | 单账户；账户设置已可配成本口径与购买权限 |

### 个人设置（账户口径）

侧栏账号区点开「个人设置」抽屉，设置随 `data/store.json` 持久化，
**立即影响风控与费用口径**，不是纯展示项：

| 设置项 | 默认 | 影响 |
| --- | --- | --- |
| 佣金费率 / 最低佣金 | 万分之 2.5 / 5 元 | 模拟盘成交扣费、风控卡的预估费用 |
| 印花税（仅卖出） | 千分之 0.5 | 卖出费用、成交流水的 `tax` 字段 |
| 过户费 | 万分之 0.1 | 买卖双向费用 |
| 滑点 | 5 bp | 仅回测成交价假设，不计入费用 |
| 购买权限 | 沪深主板 / 创业板 / 科创板开通，北交所关闭 | 未开通板块在 `check_plan` 里判 `BLOCK`，模拟盘选股与委托撮合也按同一份权限过滤 |

板块键统一为 `sh_main / sz_main / gem / star / bse`，由 `universe.board_key()`
按标的元数据或代码段推断，前后端共用同一套键，告警文案里的板块名也从
`constants.BOARD_META` 取，不在 UI 里硬编码。

### 选股：三个入口，一套条件模型

选股页顶部切换三种模式，最终都收敛到同一份 spec（`weights / filters / sort / top_n`），
因此结果列表、详情、计划卡只有一份实现：

| 模式 | 输入 | 适合 |
| --- | --- | --- |
| 多因子 | 从策略库挑一套存好的权重 | 已经有验证过的打法，日常复用 |
| AI 问股 | 一句话，例如「主力净流入前10的创业板股票」 | 临时起意，不想点表单 |
| 条件筛选 | 表单式构造条件 | 精确控制，或给 AI 结果补条件 |

**AI 问股**不是把句子丢给模型。解析链路是：

```
排除词 → 数量（前 N）→ 排序（按 X）→ 指标+阈值（同义词表匹配）
→ 行业/板块/指数成分 → 固定说法（白马股、放量、低估值…）→ 模型兜底 → 未识别回显
```

- 34 个字段 × 中文同义词表（`core/fields.py`）是核心资产，字段新增只需加一行
- 没有配置模型 key 时**规则链路照样完整可用**，模型只是兜底
- 解析结果以条件 chips 呈现，**可逐条删除**，删完按剩余条件自动重跑
- 未识别的片段显式提示，不静默丢弃

**自定义策略**：抽屉里可调权重（滑杆 0–3）、条件（同一个条件构造器）、
排序字段与方向、入选数量、同行业上限、是否排除 ST，保存后可随时运行 / 编辑 / 复制 / 删除。
内置策略标记 `builtin`，保存时自动另存副本，不会被改坏。

界面不出现 `mode` 这个词，而是按设置推导并提示后果：

- 只有权重 → 全池按权重打分
- 只有条件 → 命中即入选，按排序字段排；此时列表最右列显示**排序值**而不是恒为 0 的「综合分」
- 权重 + 条件 → 先卡条件，再在命中池内打分

### 市场全景与温度

行情页顶部一条横向全景（桌面常驻，平板/手机折叠成一行摘要，避免首屏把当前标的挤出去）：

- **市场温度 0–100**：涨跌家数 30% / 涨停强度 15% / 指数动量 20% / 量能 15% / 站上 MA20 比例 20%。
表盘右侧同时给出**五项分项拆解与原始值**，分数可核对，不是装饰性指针
- **涨跌宽度**：涨跌家数条形 + 涨停 / 跌停 / 成交额；创业板指与沪深 300 差值 ≥ 2pt 时
提示「小盘强于大盘 / 大盘强于小盘」
- **7 大指数**：上证 / 深证 / 创业板 / 科创 50 / 沪深 300 / 上证 50 / 中证 500，
点位、涨跌幅、成分涨跌家数、成交额、迷你走势；点击展开详情抽屉
（60/120/250 日走势、5/20/60 日涨跌、成分结构、领涨领跌可下钻到个股）

指数点位直接取**真实指数日线**，不再由成分股合成；成分结构用东财官方成分表
（沪深 300 = 300 只、上证 50 = 50 只、中证 500 = 500 只、科创 50 = 50 只、
上证指数按定义取全部沪市）。拿不到官方成分表的指数（深证成指、创业板指）
**不显示成分涨跌家数**，只给指数自身走势——不用「全板块」冒充「成分股」。

温度表盘刻意避开红绿（红绿只表达涨跌，见 ADR 0003），用冷灰 → 主色 → 琥珀的单色梯度。
温度的五项输入全部来自全市场 5000+ 只的真实横截面，样本量与计算口径可在表盘右侧核对。

### 区间化信号（核心算法）

1. **波动率标尺**：`atr = ATR(14)`，作为所有区间宽度的基本单位
2. **建仓区**：以 MA20 与布林中轨为锚，`anchor ± 0.45·atr`
3. **加仓区**：`entry_low − 0.85·atr`，与止损区严格不相交
4. **止损区**：`entry_low − 1.15·atr`，跌破即失效
5. **目标区**：TP1 = `entry_high + 1.6·atr`，TP2 = `+2.8·atr`
6. **分批**：4 : 3 : 3，按 `单笔风险 R ÷ (建仓均价 − 止损中值)` 反推股数并取整到 100 股
7. **置信度**：趋势一致性、量能配合、因子排名、距布林上轨距离加权，0–100

### 实验室：回测 / 自进化 / 模拟盘

页面是左右两栏：**左栏是战法清单**（打板 / 一进二 / 波段 + 自定义），点一条就在右栏加载它
自己的回测、持仓、进化；左栏可以拖拽排序（顺序存 `store.json`，只影响展示），可以新建、
编辑、删除自定义战法（内置战法写在代码里，只能「另存为副本」）。「战法数 / 平均胜率 /
最优卡玛 / 模拟盘总净值」这四个合计数挪到了**持仓页**——它们是横向对比，和持仓、净值是
同一层问题，摆在实验室顶部会把「今天选了什么」挤出首屏。

三块内容共用一份「回测面板」，因果顺序是固定的：回测看这条策略历史上什么水平 →
进化搜一组更好的参数 → 模拟盘按当前参数一格一格往前走。

**策略集**三条：**打板**、**一进二**、**波段**。弱转强不是一条策略，是打板的**出手时间**——
次日开盘高开 1%~7% 才按：高开不足说明承接没来，高开过头已经接近一字板，买不到也没溢价。
打板选的是**今日涨停池**（按连板数降序取前 3），不看大盘位置；一进二把池子收窄到
`pool_limit_min = pool_limit_max = 1`，只做**昨日首板、次日高开 1%~7%** 的「分歧转一致」，
连板高度不一致的票在这一条里根本不进候选；波段选的是**中期动量 + 量能**，
沪深300 在半年线下方时半仓、只买行业抱团的票。

**回测口径（先读这段，再看数字）**

| 项 | 口径 |
| --- | --- |
| 因子 | **只用价量**。`factor` 表只有当前截面、`flow` 只有三十来天，所以估值为代表的权重会被摘掉、剩余权重重归一，摘了什么逐条写在 `dropped` 里并显示在界面上 |
| 成交价 | 信号次日**开盘价**（含 5‱ 滑点）。用当日收盘价成交是最容易骗过自己的未来函数 |
| 进场 | **每天**扫描空缺仓位、补足到 `top_n`；已持有的标的不会因为排名下滑被卖，只会被止损 / 止盈 / 时间止损带走 |
| 结构参数 | 先读策略自己声明的 `top_n` / `max_per_industry`，再让显式 `params` 覆盖。**回测、模拟盘、进化基线三处必须同口径**，否则抽屉里「回测」和「进化原始策略」会并排放着两个用不同持仓数跑出来的数字 |
| 不撮合 | 开盘一字涨停买不进、一字跌停卖不出（用开盘跳空判断，不看当日涨跌幅） |
| 同一根 K 线两边都碰到 | 按**止损**结算（保守） |
| 股票池 | 按最新成交额取前 600 只。这是唯一承认的轻微未来函数——全市场 5579 只 × 340 天装一次面板要几分钟，144 次遗传评估直接不可用 |
| 成本 | 佣金 / 印花税 / 过户费按个人设置，滑点单列 |

`backtest.MODEL_VERSION` 跟着撮合规则走。规则一改就加一，API 层把旧版本的回测判为过期
**直接不返回**——两套口径的数字同时挂在卡片上，比没有数字更危险（实测改成每日补仓后，
同一条动量策略从 -12.75% 变成 -40.08%）。

- `v2`：进场改为每天补空缺仓位，删除 `rebalance` 基因
- `v3`：结构参数改为「先读 spec 再让 params 覆盖」。此前一律用 `DEFAULTS`（`top_n=8`），
而策略声明的是 10、进化基线也按 10 跑，两个数字并排显示却不可比。修完 6 条策略里有
5 条数字变了，动量 `-40.08% → -39.29%`、低波红利 `-24.19% → -15.49%`

**自进化（遗传搜索）**

每天收盘后为每条策略跑一轮，窗口 60 天（约三个月）。窗口不是越长越好：目标是持有 1~6 天的
短线策略，60 天跨得过一次风格切换，再长就是拿几个季度前的行情调今天的参数。天天跑、
极少换，才是遗传搜索安全的用法——采纳与否由样本外门槛决定，不由分数决定。

- 搜索空间：12 个因子权重 + 6 个结构参数（持仓数 / 行业上限 / 止损与两档止盈的 ATR 倍数 / 时间止损）
- 目标函数：`min(Calmar, 4) + 0.6×(胜率−50%) + 0.2×(平均仓位−50%) − 0.02×换手`，
已了结交易少于 8 笔额外压分。Calmar 封顶和仓位项都是必需的：不封顶时「把回撤压到 1%」
就能刷到 5.3 分，而压低回撤最简单的办法是让账户少买点——那是拿「钱没买满」换分数
- 撒点：初代一半贴种子、一半全空间随机；每代固定掺 15% 外来移民。少了后两条，种群会
收敛到一个盆地就不动（实测 6 代最优分数一动不带动）
- 整数基因的变异步长按区间宽度定标，不按固定 ±1 走
- 跑完做一次**样本外验证**：最后 30% 的交易日没参与搜索，只在这里各跑一次，
比较「进化后」与「原始策略」。分差在 ±0.2 内判「打平」，不硬判胜负
- **采纳门槛**：样本外 edge > 0.2、样本外赚钱（或比基线少亏）、了结交易 ≥ 6 笔（按样本外
天数折算）、平均仓位 ≥ 20%、换手不高于上次 1.5 倍、模拟盘执行质量无异常。分数不作为
采纳依据——搜索每次都会给出「比基线分高」的基因组，那是搜索本身保证的

**模拟盘**

每条策略一个独立账户（各 100 万），只吃真实落库的下一根 K 线，一天一格。
程序停几天再打开会按交易日历逐格补齐（上限 30 格），不会错位。
`POST /lab/paper/tick?force=true` 只重算计划卡与委托，不重复撮合——否则会把今天的
止损/止盈按同一根 K 线再执行一次，持仓被卖两遍。

**复盘经验库（**`data/journal/`**）**

模拟盘每天收盘后会写一篇 md，再拿它和历史成交统计一起重写一份滚动《经验》。
这两份文本不只是给人看：**下一次选股挂单前，它们会被整段喂给模型复核候选**。
所以口径必须钉死，否则模型学到的是错的。

「T+1 波动大于 3%」= **当日开盘买入、次日开盘就能卖出时的收益 ≥ 3%**。两头都用开盘价：
本系统的成交价就是次日集合竞价的成交价，用收盘价衡量会出现「账上说赚、实际卖不到」的差。

| 归因 | 含义 | 例 |
| --- | --- | --- |
| 已买入 | 当日有成交 | 成交价 4.45 |
| 挂了没成 | 挂了委托，开盘被闸门挡掉 | 高开 +8.6%，越过 7% |
| 没挂单 | 计划卡上有，但没有委托 | 仅备选 · 仓位已满 / 模型否决 |
| 没进候选 | 候选池里有，排名不够 | 候选第 7 名，只挂前 3 名 |
| 不在池子 | 当日策略条件根本没过 | 没涨停 / 连板 4 超出 1~2 板 |

**射程内与射程外必须分开统计。** 打板只做涨停股，一只没涨停的票次日涨 8% 不是「漏掉」，
是另一套买点的事。混在一起算抓到率，结论会变成「应该去买没涨停的票」——那不是改这套规则，
是换一条策略。每日 md 的「教训」一节因此只对**射程内**的漏掉下结论，射程外单独记一笔说清
钱漏在哪。这条界线是这套经验库最容易被带歪的地方（实测 227 只里 210 只是「没涨停」，
按全部口径算抓到率 0%，会得出完全错误的改进方向）。

- 落盘：`data/journal/days/YYYY-MM-DD.md`（每日）+ `data/journal/LESSONS.md`（滚动经验）
- 《经验》每条都必须引用实数（胜率、某类原因漏几只、平均收益），禁止「注意风险」这类
无法反驳的空话——它永远不会错，也就永远没用
- 模型没接入、限流、超时三种情况下，**不会**用规则版覆盖已有的模型版经验
- 选股复核（`paper._next_plans`）：模型只能**否决**、不能新增、不能改仓位；没把握就放行。
未配置模型或调用失败时照常挂单——一段网络故障不该让账户当天停摆

---

## 4. 快速开始

### 依赖

- Python 3.11+（`fastapi`、`uvicorn`、`pydantic`）
- Node.js 20+

### 一行命令

```bash
make install      # 安装前后端依赖
make sync         # 首次全量同步真实行情（5578 只 / 约 19 分钟，之后增量通常 1 分钟内）
make status       # 看库里有多少标的、多少日线、最近同步时间
make dev          # 提示需开两个终端
make serve        # 构建前端 + 单进程托管 → http://localhost:8000
make check        # 全量检查：四层架构边界 + 前端类型
make layers       # 只跑四层架构边界检查（core ← data ← engine ← api）
make audit        # 三档断点布局审计
make docker       # 容器启动
```

`make help` 可列出全部命令。`PY=/path/to/python make api` 可指定解释器。

### 数据必须先同步

工作台不内置任何数据，`data/alphaforge.db` 为空时界面会显示「等待数据同步」而不是报错。
首次使用必须先跑一次全量同步，否则所有列表为空：

```bash
export PYTHONPATH="packages/core:packages/data"     # Windows 用 ; 分隔
python -m alphaforge_data sync --only all --workers 24
```

只补某一步可以 `--only daily` / `--only factor`。同步是**幂等**的：
库里有数据的票只补缺口（落后几天补几天，没有的整段拉 520 根），重复跑不会产生重复行。
`all` 模式下，当天收盘后已经跑出终值的步骤（标的名单 / 指数 / 因子）会被跳过，
再点一次同步通常几秒就结束；要强制重跑加 `--force`。

ROE / 行业与分红送配不按天拉：前者只在「出现新上市代码（行业为空）或距上次超过 7 天」时跑，
后者每天只增量查最近 7 天的除权公告——事件已落 `bonus_event` 表，复权因子从库里读整个日线窗口。

### 开发模式（前后端分离，热更新）

```bash
# 终端 1 — 后端
pip install fastapi "uvicorn[standard]" pydantic
python -m uvicorn alphaforge_api.main:app --reload --port 8000 \
  --app-dir packages/api

# 终端 2 — 前端
cd packages/web
npm install
npm run dev            # http://localhost:5173，/api 自动代理到 8000
```

### 生产模式（单进程托管前后端）

```bash
cd packages/web && npm run build && cd ../..
python -m uvicorn alphaforge_api.main:app --host 0.0.0.0 --port 8000 \
  --app-dir packages/api
# http://localhost:8000
```

`main.py` 检测到 `packages/web/dist` 存在时，会自动挂载静态资源并把未命中的路由
回落到 `index.html`，因此前端使用 history 路由无需额外配置 Nginx。

### 配置

复制 `.env.example` 为 `.env` 后导出即可，全部有默认值：

| 变量 | 默认 | 作用 |
| --- | --- | --- |
| `AF_DB` | `data/alphaforge.db` | 行情库路径（SQLite） |
| `AF_BARS` | `520` | 日线保留根数（同步时的默认抓取深度） |
| `AF_STORE_PATH` | `data/store.json` | 用户数据（自选 / 持仓 / 流水）路径 |
| `AF_LAB_PATH` | `data/lab.json` | 实验室产物（模拟账户 / 回测 / 进化）路径 |
| `AF_AUTH_PATH` | `data/auth.json` | 登录凭证与会话存储路径 |
| `AF_AUTH_SESSION_DAYS` | `7` | 登录有效期（天） |
| `AF_AUTH_DISABLED` | 空 | 置 `1` 时关掉登录守卫，供本地审计 / 截图脚本使用 |
| `AF_CORS_ORIGINS` | `localhost:5173,…` | 允许的跨域来源 |
| `AF_LLM_BASE_URL` | 空 | AI 问股的模型兜底，不配则纯规则解析 |
| `AF_LLM_API_KEY` | 空 | 同上 |
| `AF_LLM_MODEL` | `gpt-4o-mini` | 同上 |

### 登录与安全

首次启动时自动生成 `data/auth.json`，**内置账号** `admin` **/** `admin`**，登录后强制改密**
（改密完成前守卫不放行，避免长期停在弱口令上）。凭证用 PBKDF2-SHA256（200k 轮 + 随机盐）
存哈希，不存明文。

| 项 | 实现 |
| --- | --- |
| 会话载体 | HttpOnly + SameSite=Lax 的 `af_session` Cookie，默认 7 天，前端读不到也不保存 token |
| 会话存储 | `data/auth.json` 的 `sessions` 数组（最多 20 条，过期自动清理），重启服务不掉登录 |
| 保护范围 | 所有 `/api` 请求（含 `/api/docs` 发起的调用）；白名单只有 `/api/health`、`/api/v1/auth/status`、`/api/v1/auth/login`、`/api/v1/sys/health` 和接口文档页本身 |
| 改密 | 校验原密码 → 重写哈希 → **作废全部旧会话**并为当前浏览器换发新 Cookie |
| 暴力破解 | 10 分钟内错 5 次锁 5 分钟，锁定期内不再校验密码 |
| 前端守卫 | 路由 `beforeEach` 先问 `/auth/status`，未登录跳 `/login?redirect=…`；任意接口回 401 也会清登录态并跳转 |
| 忘记密码 | 删除 `data/auth.json` 后重启服务，恢复内置 `admin` / `admin` 并重新要求改密 |

守卫放在 **HTTP 中间件**里而不是逐个路由挂 `Depends`：新增接口默认就是受保护的，
不会因为「忘了加依赖」漏一个。凭证与业务数据分文件，所以 `store.json` 可以随手备份分享。

已知取舍：单用户、无角色权限；本地 http 部署时 Cookie 无 `Secure` 标记（回环地址上可用，
上公网请配 HTTPS 并把 `routers/auth.py` 里的 `secure` 打开）；`AF_AUTH_DISABLED=1`
会让所有人免密进入，只在跑审计脚本时临时用。

### 备份与迁移

整套行情就是一个文件：

```bash
cp data/alphaforge.db backup-$(date +%F).db     # 备份
rm data/alphaforge.db && make sync              # 重建
```

`data/store.json` 是用户数据，与行情库分离，删库重同步不会丢自选与持仓。

### Docker

```bash
docker compose -f deploy/docker-compose.yml up --build
```

多阶段构建：Node 编译前端 → Python 运行时，最终镜像不含 Node 与 `node_modules`。
`data/` 以命名卷挂载，重建容器不丢自选与持仓。

### 质量检查

```bash
cd packages/web
npx vue-tsc --noEmit      # 类型检查
npm run build             # 生产构建

node scripts/audit-layout.cjs   # 三档断点布局审计（溢出 / 截断检测）
node scripts/shots.cjs "/overview,/market" 1440x1000 tag   # 分区截图
```

---

## 5. API 一览

基础前缀 `/api/v1`，统一响应体：

```json
{ "code": 0, "msg": "ok", "data": { } }
```

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/auth/status` | 登录态：是否已登录、是否待改密、会话有效期（免登录） |
| POST | `/auth/login` | 登录，成功即下发 HttpOnly 会话 Cookie（免登录） |
| POST | `/auth/logout` | 登出，作废当前会话并清 Cookie |
| POST | `/auth/password` | 改密：校验原密码后重写哈希，作废其它会话 |
| GET | `/sys/health` | 健康检查 |
| GET | `/sys/meta` | 版本、交易日、风控参数 |
| GET | `/sys/tasks` | 定时任务状态 |
| GET | `/sys/profile` | 个人设置（成本口径 + 购买权限 + 板块元数据） |
| PUT | `/sys/profile` | 保存个人设置（只提交改动项，越界返回 422） |
| GET | `/data/status` | 数据状态：覆盖标的数、截至交易日、各表行数、最近同步 |
| POST | `/data/sync` | 触发后台同步（并发时返回 409） |
| GET | `/data/sources` | 数据来源与口径说明（前端详情弹窗直接渲染） |
| GET | `/overview` | 首页聚合（账户 + 绩效 + 市场 + 计划卡 + 告警） |
| GET | `/market/overview` | 市场全景：涨跌家数、涨跌停、成交额、7 大指数、温度 |
| GET | `/market/indices` | 7 大指数快照（点位 / 涨跌 / 成交额 / 成分家数 / 迷你走势） |
| GET | `/market/indices/{code}?days=` | 单指数详情（区间走势 + 成分涨跌） |
| GET | `/market/temperature` | 市场温度 0–100 + 五项分项拆解 + 档位 |
| GET | `/market/quote?code=` | 单只报价（库里同步下来的截面，一天一变） |
| GET | `/market/live?codes=&indices=` | **实时报价**（盘中轮询，3 秒 TTL；返回 `session` / `as_of` / `is_live`） |
| GET | `/market/search?q=&limit=` | 标的检索（多通道 + 相关度排序） |
| GET | `/market/bars?code=&freq=&adjust=&limit=&indicators=` | K 线 + 指标 + 叠加计划卡 |
| GET | `/market/minute?code=` | 当日分时（逐分钟 + 真实均价线，盘中 20 秒追一次） |
| GET | `/market/ranking?kind=` | 涨幅 / 跌幅 / 成交额 / 换手榜 |
| GET | `/market/sector-flow` | 板块资金 |
| GET | `/market/stock-flow?code=` | 个股资金 |
| GET | `/market/symbols` | 标的池 |
| GET | `/watchlist` | 自选分组与成分 |
| POST | `/watchlist/items` | 加入自选 |
| DELETE | `/watchlist/items?code=&group_id=` | 移出自选 |
| POST | `/watchlist/groups` | 新建分组 |
| DELETE | `/watchlist/groups/{id}` | 删除分组 |
| GET | `/portfolio/summary` | 账户汇总 |
| GET | `/portfolio/holdings` | 持仓明细 |
| GET | `/portfolio/equity?days=` | 净值曲线 + 基准 |
| GET | `/portfolio/trades` | 成交流水 + 统计（各策略账户合并，只读） |
| GET | `/select/strategies` | 策略列表（内置 + 自定义） |
| POST | `/select/strategies` | 新建策略 |
| PUT | `/select/strategies/{id}` | 更新策略（内置不可改，返回 400） |
| DELETE | `/select/strategies/{id}` | 删除策略（内置不可删） |
| GET | `/select/fields` | 字段词典（分组 / 单位 / 比较符 / 同义词 / 分类可选值 / 是否可加权） |
| GET | `/select/examples` | 问财式示例问句 |
| POST | `/select/parse` | 只解析不执行：一句话 → 条件 + 排序 + 建议名称 |
| POST | `/select/run` | 运行选股（按策略 id，或直接传 spec） |
| POST | `/select/query` | 问财式：解析 + 执行，条件与结果一起返回 |
| GET | `/signal/plans` | 当日计划卡（候选取自选股结果，过滤已移除） |
| GET | `/signal/plans/dismissed` | 已移除的计划卡（只回快照，可恢复） |
| DELETE | `/signal/plans/{id}` | 移除一张计划卡（写入 `store.json`，可撤回） |
| POST | `/signal/plans/{id}/restore` | 恢复已移除的计划卡 |
| GET | `/signal/plans/{id}` | 单张计划卡 |
| POST | `/signal/plans/preview` | 指定标的预览计划卡 |
| POST | `/signal/risk/check` | 事前风控校验 |
| GET | `/lab/overview` | 实验室聚合：每条策略的回测精简、模拟盘快照、进化结论 + 今日全部计划卡 |
| GET | `/lab/strategies/{id}` | 单策略详情：账户快照 + 完整回测（含净值与成交）+ 进化结果 |
| POST | `/lab/backtest` | 跑回测并落盘（同步，默认 750 天 / 600 只） |
| GET | `/lab/backtest/{id}` | 取存档回测（旧撮合模型算的会被判为过期，返回 404） |
| POST | `/lab/evolve` | 启动自进化（后台线程，重复发起 409） |
| GET | `/lab/evolve/status` | 进化进度：当前代 / 已完成评估 / 累计最优 / 结果 |
| POST | `/lab/evolve/apply` | 采纳进化结果：写回策略权重与参数，代次 +1 |
| POST | `/lab/paper/tick` | 模拟盘推进一格；`force=true` 只重算计划卡与委托，不重复撮合 |
| POST | `/lab/paper/reset` | 重置模拟账户（重新开 100 万） |
| DELETE | `/lab/strategies/{id}` | 删自定义战法，连带清掉它的账户、回测与进化记录；内置战法返回 400 |
| PUT | `/lab/order` | 左栏拖出来的战法顺序，整份覆盖写进 `store.json` |
| GET | `/lab/plans` | 跨策略的今日计划卡汇总 |
| GET | `/journal` | 经验库索引：每日 md 列表 + 滚动《经验》+ 全部平仓统计 |
| GET | `/journal/days/{date}` | 某一天的复盘 md 原文 |
| POST | `/journal/rebuild?date=` | 重写某天的 md（默认最新交易日） |
| POST | `/journal/lessons` | 重写滚动《经验》（有模型用模型，没有用统计口径） |
| GET | `/journal/export` | 整本经验库合成一个 md（备份 / 换模型复读） |

交互式文档：`/api/docs`

---

## 6. 设计系统

界面刻意避开「通用 SaaS 卡片套件」的观感，采用**冷灰仪器面板**语言。

| 令牌 | 值 | 用途 |
| --- | --- | --- |
| `--af-bg` | `#eef0f4` | 页面底色（冷灰，非奶油白） |
| `--af-surface` | `#ffffff` | 面板 |
| `--af-ink` | `#0e1117` | 主文字 |
| `--af-brand` | `#1f4fd8` | 唯一主色 |
| `--af-up` | `#d92d20` | 涨（A 股习惯：红涨） |
| `--af-down` | `#039855` | 跌 |
| `--af-radius` | `8px` | 统一圆角 |
| `--af-chrome` | `58px` | 侧栏品牌区与顶栏共用的横向带高度 |

约定：

- **红绿只表达涨跌**。信号标签用蓝（建仓/加仓）与琥珀（减仓/离场），
区间色带用空间语义（止损在下为绿、目标在上为红）
- **不用等距阴影卡片**。区块层级靠 1px 边框与底色差，而不是投影
- **面板头固定 46px**，标题 13px/650，副标题 11.5px 灰
- **数字一律** `tabular-nums`，避免涨跌跳动时列宽抖动
- 导航为**左侧边栏**（品牌区 + 图标菜单 + 底部账号区）+ 移动端底部 tab；
导航项由 `constants/nav.ts` 单一数据源生成，折叠状态存 `localStorage`
- **折叠开关放在顶栏最左侧**，不放在侧栏底部——底部留给账号信息
（头像 + 账户名 + 账户模式 + 更多），折叠后账号区只留居中头像；
侧栏开关统一由顶栏承担后，侧栏内部只负责「我是谁、我在哪」
- 侧栏展开 `216px` / 折叠 `62px`，折叠后只留居中图标（`title` 提供名称提示），
平板首次进入默认折叠，避免挤压内容
- 图标为**自绘 SVG**（`components/AppIcon.vue`，24×24 网格、1.9 描边、`currentColor`），
不引入第三方图标库：单图标绘制命令 ≤ 4 条，靠轮廓而非细节保证 16–18px 下可辨

### 响应式

| 断点 | 宽度 | 布局 |
| --- | --- | --- |
| desktop | ≥ 1200 | 左侧边栏展开 216px + 顶栏（页面标题/指数/搜索）+ 左栏自选 + 主图；计划卡 3 列 |
| tablet | 768–1199 | 侧栏默认折叠 62px；单列；计划卡 2 列；表格隐藏次列 |
| mobile | < 768 | 无侧栏，顶栏只留 AF 标识 + 指数 + 搜索，底部 tab 导航；计划卡 1 列；统计条 2×2 |

断点值来自 `composables/useBreakpoint.ts`，首帧即按 `window.innerWidth` 定档，
避免挂载后切换造成表格列闪动。

---

## 7. 架构决策记录

关键取舍写在 `docs/adr/`，改方案前请先读对应记录：

| 编号 | 主题 |
| --- | --- |
| [0001](docs/adr/0001-layering-and-synthetic-data.md) | 四层分包与确定性合成行情（为什么不用 pandas；合成部分已被 0006 取代） |
| [0002](docs/adr/0002-zone-based-signal.md) | 用区间化信号替代买卖点（ATR 标尺与分批逻辑） |
| [0003](docs/adr/0003-visual-system.md) | 冷灰仪器面板视觉系统（红绿边界与导航形态） |
| [0004](docs/adr/0004-account-profile-and-search.md) | 账户口径进入风控，搜索改为多通道检索 |
| [0005](docs/adr/0005-nl-query-strategy-and-panorama.md) | 自然语言选股、可编辑策略与市场全景（词典、条件模型、温度） |
| [0006](docs/adr/0006-real-market-data.md) | 真实行情数据接入，下线确定性合成行情（三源分工、复权推算、实测坑表） |
| [0007](docs/adr/0007-realtime-quotes.md) | 实时行情：批量轮询 + 短 TTL 缓存 |
| [0008](docs/adr/0008-weak-to-strong-buy-point.md) | 短线买点收到「弱转强」：强弱判据、出手节点、封板验证的代价 |

## 8. 编码规则

`packages/` 下的 Python / TypeScript 代码统一遵守 [`AGENTS.md`](AGENTS.md)：
贴合既有风格、校验与捕获只放信任边界、注释只写 WHY、异常向上抛、
输出最小可用实现。动代码前先读它。

## 9. 已知边界

- 行情、资金流、财报字段全部来自公开接口的真实数据，**不构成投资建议**
- **实时只在盘中**：个股报价、自选、7 大指数、分时曲线是 3 秒 / 20 秒级实时；
涨跌家数、涨停家数、市场温度、成交额合计、涨跌幅榜需要全市场同一时刻的截面，
仍是同步批次口径（一天一变）。界面上只有实时的那几处会打「实时 HH:MM:SS」标记，
收盘后统一显示「已收盘」并停止轮询
- 实时数据源挂掉或限速时，界面降级为显示上一次成功的价并标 `stale`，
不会把旧价伪装成实时；超过 2 分钟仍取不到就显示「—」
- **ROE 取最新年报**（不是最新报告期）。`WEIGHTAVG_ROE` 是年初至今的累计口径，
三季报的 ROE 不是年化 ROE，拿它筛「ROE 大于 15%」等于要求「三个月赚 15%」；
行业分类仍取最新报告期，保证当年新上市的票也有行业
- 全量同步约 19 分钟；之后每次增量通常 1 分钟内——收盘后当日那根 K 线由全市场快照直接拼出
（5578 次逐只请求 → 1 次），逐只抓取只负责补快照覆盖不到的票
- 历史成交额为**估算值**（`量 × 均价`），仅最新交易日用快照真实成交额覆盖；
指数日线的成交额恒为 0（源不提供，不编造）
- 量比由日线自算（`当日量 / 5 日均量`），源本身不提供量比字段
- 资金流只有主力净额与超大单净额，大单由两者相减反推，中单/小单留 0 **不编造**
- 停牌股若在停牌期间除权，复权因子的锚点会落在它自己的最后一根而非全局最新日，
属已知的极小概率错位，当前不处理
- AI 问股的召回边界受同义词表覆盖度限制；未命中的片段会在界面显式提示，
可改用条件筛选补上。模型兜底需自行配置 `AF_LLM_BASE_URL` / `AF_LLM_API_KEY`，
不配也能完整使用规则链路
- 分层依赖由 `make layers` 静态校验（分层层级 + `core` 的 I/O 与第三方依赖白名单）；
它只查 import 关系，查不出「`engine` 绕过 `repo` 自己拼 SQL」这类语义越界
- `M13 回测`、`M14 多账户` 未实现，属 V1.0 范围；账户设置已支持单账户的成本口径与购买权限
- 登录是**单用户**的：一个账号、无角色与权限分级，多设备共用同一份自选与持仓；
多人使用需把 `store.json` 改为按用户分片，并补一套鉴权模型
- 用户数据仍是单文件 JSON；登录只解决「谁能进来」，不改存储形态，换多用户需换库

![](data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAA08AAAP7CAIAAAAMByIuAAAQAElEQVR4Aey9B5xVxd3/v8vu0gUEAUURwSg2FDvYY89ji4+aqH9bojF2je2xxY6x8AvBhj1qjD0xJiZRDHaFiGJBVFRAEJEmSFk67P/Njh6vd+vdveXce9/3NR7nzPnOzHfec86cz/kOYote/iQgAQlIQAISkIAEck1g2223bYILffr0ue222958883hw4e/8sorhxxySFIjNNuixJ8EJCABCUhgNQH/kYAE8oxAWVnZeeedt/32248ePfqNN96oy3vVXl1kLJeABCQgAQlIQALxJZAo9f7f//t/VVVVdfmq2quLjOV1E/CKBCQgAQlIQAI5JZAk9VauXFmPO6q9euB4SQISkIAEJCCBegl4MUcENt98880224wNXKJ6Qeq9+eabf/3rX8ePH1/TI9VeTSaWSEACEpCABCQggVgTeP/990844YQbb7wxSD18/fDDD5966qnFixeTT0qqvSQgnkpAAhkhYKMSkIAEJJArAqq9XJG3XwlIQAISkIAEJFAfgY4dO/785z9nxzYYlZWVXXjhhffff/+WW24ZShp5jJvaa6TbmklAAhKQgAQkIIECJ9C7d+8DDzxwhx12YJxIvfCXrbBjO27cOEoan1R7jWelpQQkIAEJZJOAfUlAAt8SiKRe4n+W8e21RvxLtdcISJpIQAISkIAEJCCBHBEoLS0NUb2mST28Vu0BwZTnBHRfAhKQgAQkULgEdtppp/B/y4j+spVUx6raS5WY9hKQgAQkIAEJxJVAIfrVuXPnmTNnzpkz5xfVv+g/2mj8WFV7jWelpQQkIAEJSEACEsgegVXVP/pbe+21f1L9O+CAA3784x9TklJS7aWES2MJSKBACDgMCUhAAvEn8P777x9//PGHJfwOP/zw2267LVXPVXupEtNeAhKQgAQkIAEJZIRAWVlZJtpV7dVP1asSkIAEJCABCUggGwRWrFjRokWahVnr1q1XN5sN9+1DAhKQgAQkkPcEHIAEMktg6dKla6yxRnr7aNWqFc2mWUKm10Vbk4AEJCABCUhAAkVCYPHixatWrWrbtm26xot2LC0tpVnVXrqQ2o4EviPgvyUgAQlIQAJNIrBgwYKWLVt27ty5oqKiSQ2srlRWVkb1jh07kqFBilR7QDBJQAISkIAEJCCBDBBIscmVK1d+8803ROPatWu3VlN/a665JtWXLVtGUzSIC6o9IJgkIAEJSEACEpBAXAig9hBqs5vxozqNRONR7UUozEhAAhLIGQE7loAEJJA5Aqq9zLG1ZQlIQAISkIAEJJB7Aqq93M9BKh5oKwEJSEACEpCABFIjoNpLjZfWEpCABCQggXgQ0AsJNJaAaq+xpLSTgAQkIAEJSEAC+UhAtZePs6bPEkiFgLYSkIAEJFDcBFR7xT3/jl4CEpCABCQggUIn8L3aK/SROj4JSEACEpCABCRQjARUe8U4645ZAhKQQP0EvCoBCRQSAdVeIc2mY5GABCQgAQlIQALJBFR7yUQ8T4WAthKQgAQkIAEJxJ2Aai/uM6R/EpCABCQggXwgoI/xJaDai+/c6JkEJCABCUhAAhJoPgHVXvMZ2oIEJJAKAW0lIAEJSCC7BFR72eVtbxKQgAQkIAEJSCC7BOKr9rLLwd4kIAEJSEACEpBAYRJQ7RXmvDoqCUhAAoVEwLFIQALNIaDaaw4960pAAhKQgAQkIIG4E1DtxX2G9C8VAtpKQAISkIAEJJBMQLWXTMRzCUhAAhKQgATyn4Aj+J6Aau97FuYkIAEJSEACEpBA4RFQ7RXenDoiCUggFQLaSkACEih0Aqq9dM5wly5dNvMnAQmkQiCdT6BtSUACEpBAbQRUe7VRqa2skWU9e/Zs508CEmgcgdLS0kY+WZpJQAISkECTCaj2moyuzorj/UlAAo0gUFVVVedT5AUJxJuA3kkgvwio9vJrvvRWAhKQgAQkIAEJpEZAtZcaL60lkAoBbSUgAQlIQAK5J6Day/0c6IEEJCABCUhAAoVOIJfjU+3lkr59S0ACEpCABCQggUwTUO1lmrDtS0ACEkiFgLYSkIAE0k1AtZduorYnAQlIQAISkIAE4kRAtRen2UjFF20lIAEJSEACEpBAYwio9hpDSRsJSEACEpBAfAnomQTqJ6Daq5+PVyUgAQlIQAISkEB+E1Dt5ff86b0EUiGgrQQkIAEJFCMB1V4xzrpjloAEJCABCUigeAjUpvaKZ/SOVAISkIAEJCABCRQ6AdVeoc+w45OABCTQHALWlYAE8p+Aai//5/C7EZx99tlXXXXVd2dp+HePHj0GDx5Ms6EtGieFfP1HzKhI9frNiu0qWEjFNmrHKwEJSEACOSeg2sv5FDTRgX79+qGoONZVn0uJBpzefvvtf6z7x1Vs6mmta9euH330UV0G1KWF0Pz666/fpUuXQYMGhdNwPPLII0NdFE8oafAYVQkV99lnH7rgGE4bPAaXgFCP7uQSBjSLcf0NYoBZos8MhCocI0HMKT5TQqZmeu2119ZZZ51E45o2zS/BAZzMdC/N99MWJCABCUggawRUe1lDneaOxo4d+8UXX5x66qmokJpNU8ilZcuWJV167rnnflHbj/LIkrrIGkRDVEJm88035zhu3DiO9STaofkp1T8yIf3+979fvHhxYq133303XKrreOmll3799deJVchPnz590qRJhx56KB5ymv20fPnyhx9+OPjMEGs6gMbac8890cSISK5yivCK0tFHH11RUdG/f/+ohAxaMxhjb5KABCRQGAQcRdwIqPbiNiMp+DN06NDx48ej6pLUD9GvM888k0uXXHIJojCFFuswRY5st912bdq0OffccxEoiQlBE1VCDAWJdsUVV8yZMwfJmORYZEkGJzHgSL6RibHcdNNNs2bNOvzwwxtZJe1mbdu2RZ8lSeHQCyG9vn373nLLLY8++ui0adNCIaIwqMNaj6jeYOZRAhKQgAQkkDkCqr3Msc1Gywg+1A/xpMTOdtllF4JwXEosbE5+t912Y2c2xO2CakGmBB1DL0gf9B9CsEOHDoSvyJOIYEXqkEvk99tvP8oxRgtSiwYpjOy5lJjYBX7rrbeQTTXdfvLJJ9lTpp2al3JYgtSj99NOOw1JSsbUOAJaSUACEpBANgio9rJBOaN9BPGU2EXNksSrqeZbtmxJYI9a3bt35xhS586did6FPJoMCcgWJ9u1HMkjBElkQgo7uUEsYhxq0RqBQHZsg03NY2QZ7KMje8rIRFwi4hgVNiZz2GGH4cm999573333ITcPPvjgxFo9e/YkaMelu+6664wzzkC5Jl5tMA9zUoNmjTRo1arVscceS5gQf3AYtw888MBQF5mLLL7sssuCt5yutdZa6GncxvJ3v/tdx44dg2U4Iruvvfbae+65h6uDBw8eOHAg5cRcCazSLO3cc889SNV11lnnwgsvpBEa53jcccdhZpKABCQggcIgkA9qrzBIp3sUvKF5MScm3uvrr79+Ygn5xJ3Wprmw5pprLlu27KWXXkIPBYHFsV27djNmzIgaRD0ceuih7B0///zzFKJ7PvroI7TF8ccfjw9oEQoJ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6d+/f/XZtwf0Hy3UVddyCeQlAZ2WQDwIqPbiMQ96IYEME1i1atXy6l9a+kGWIc5Qb4mtbb755pyOGzeOY11p8eLFv6/+kXnuued+8d2PfF1VLJeABCQggWYSUO01E6DVJZAGAnU10aVLl/PPPx91hLqqy6Yx5e+9994555xz8cUXT5s2rTH2wWbPPfccMmTI6aefHk7rPxIp3G677YjYEbf7Nlj33b8Sd2wXLVr09ddfjx079tprr8Wejd/6m/WqBCQgAQk0n4Bqr/kMbUECmSLQqlWrtddeu3Xr1pnqoN52u3Xr1qlTp/Ly8nqtvr242267oU0J0X0XrfvFu+++O2XKFE6HDh2KqkP77bffftgMGjSIPEfy66+/PnkSl4JSJGTYTGn7rUP+SwISkEB+EsiE16q9TFC1TQnUQqBPnz4XXXTR4YcffuONN95zzz2XXHLJOuusgx1K6K677tpnn33Ik9geRf0QD6PkyiuvRBIlyiD037HHHnvLLbfcd9999957L2G/Aw88kFokqlDxuOOOu/DCC2mfqyiqsLuKfkJF1fpn9dZaa61TTz112LBh1KXW7373u4EDB9IaXqHAyIQ/XUfj5OtKLVu2JFDH1e7du3MMqXPnznPmzAn5K664AtmH/iOwd+mll+J2zZ1cSig/7bTTiPyFWh4lIAEJSCAtBFR7acFoIxJomMCGG26ItJo6deqoUaNmzZq10UYbHX300fVUmzBhwuuvv75w4cLly5e/8cYbL7744owZM0455ZQf//jHq1atGjly5Lhx49q3b3/wwQfvv//+UTs77LDDGmusgT26CjV5zDHH0Gl0NSnToUMH1NX222+/YMGCl19+edKkSV27dsWrbbfdFifDf2/xxRdfjBgxYsyYMUl1E0/XXHPNZcuWvfTSSz179mRLl0sc27Vrh8PkQ0LFIj0J/rGbjJ6j30033RQRiaxEaKIsYUJ5MPbYCAKaSEACEmgsAdVeY0lpJ4FmEnjllVeIuqGi/vrXvz711FNLlixBhxG6q6vZiRMnPv/880uXLl2xYgW1nnjiiV69em2yySbz5s27+eab7777biJhw4cPLysrGzBgQIsW3z7LX331FYE0In9EENFPBNgQVXV1sfPOO6PPqHLttdfef//9xALffvttFOQuu+zy73//m31YKqIaH3rooVdffZV8XQlVR6gSGde2bVskHWYcyVOXPAmpt+eeezIERsRpSPjJJi9Hwn4kMqHcowQkIAEJpJfAt2+I9DZqazEioCuxIUDIjU1Y4nBXX331ySef3Lp164qKCnZmG+/gBhtsgP3kyZMJ+4Va48ePRw6iz9Zee+1QwiUif+Rnz56NjKOL6BKFSYnN5fLy8g8//HD+/Pnh0meffUYoEY0YTjcrhSgAABAASURBVFM6ouTQl5ttthm1OC5atIjoI3nSo48+itQ74ogjCOPVkxCFGJskIAEJSCC9BFR76eVpaxKonQDbmmzC7rrrrmipN99888knnyS2V7tp+krpFOW3ePHi9DX5g5aQnueee25iePK1117r27cvIyW299ZbbxHtS6yAJ8QjL730UmJ+7777LvE8NnbJU0Iik2hsXgISSD8BWyxWAqq9Yp15x51dAkTRevTo8c0334wePfqZZ55ZuXIlO7DBhblz5xKBW3fddcNp4n/oEEqi4/Tp0xGL6623Hlu6oZBmW7ZsSQtcCiXszIZd3fDHBLFnmzVcqnkk+Icc3GijjTp06BCurr/++jgTtRYK6zruscceY8eOTVRphPcIN+644460TDyvroqWS0ACEpBANgmo9rJJ276Kl8CyZcsQXp06ddpqq62OOuqoAw44IGgyiEydOhXJhUI69dRTCXFtscUWFIY0b948NmrZ8z3ssMPOOussVN2kSZPYZiWi9qtf/Yoj7dDsK6+8QguhysYbb3zxxRdzFXu6mzhx4ttvvx0u1TxSES2IwrvssstOOOEEeh84cOD8+fNffPFFjBcuXIgqJVZ3+umnH3/88ZREidAdeQJ1yDsyUWIrtn///pyus846+3z3XxlzapKABCQggRwSUO3lEL5dFxEBIl5IKKQbMghB9sYbbyxbtiyMf/jw4e+88w6hvu22265t27ZsgIZyjpWVlSNGjEB1EczbYIMN2Am9/fbbiQ4Sz9tpp50222wz4moPPvhg4n9CQXUaGTBgQJs2bWj2j3/8YyQEaTApzZ49+5Zbbvn444/Rhbvvvnvv3r2nTJly1113UYIlWhC36WvrrbfGPUqiRNzutB/+VSlELgcPHrzffvuxOcsWbfhTenjbr1+/qJYZCUhAAhLICYHmqL2cOGynEshXAn/7298Ikj3++ONXXXUVR9TS+eefP23atPnz5996660nn3zyiSeeSHTtzjvvRC0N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wux6lIAEJCABCUhAAoVJQLVXmPPqqCQgAQlIoKkErCeBQiOg2iu0GXU8EpCABCQgAQlIIJGAai+RhnkJpEJAWwlIQAISkEA+EFDt5cMs6aMEJCABCUhAAnEmEG/fVHvxnh+9k4AEJCABCUhAAs0joNprHj9rS0ACEkiFgLYSkIAEsk9AtZd95vYoAQlIQAISkIAEskdAtZc91qn0pK0EJCABCUhAAhJIDwHVXno42ooEGkOgR48egwcPPvLIIxtjnFGbfv363X777WeffXZdvSS6isN/rOPHpVpb2Geffe666y4GSzu1GlhYVASuuuqqum6VRA6Y1XNPJloWWd7hSqC5BFR7zSVofQnURQDFc9111yXKnc0333zZsmWvvPJKPVUQSXUoq9XFkX7i3bn6vBH/RFXoNKp17rnntmnTpn///okNoP9QgZjVTIsXL/7973//i4QfpxTWtKSERg499NAVK1Z06NBht912o8RUYASYYu6WxJunrjwCjrG/9tpre+65J0qOlGSJAU/K0KFDaRPLmilU4dateSmlEtrH58THIaXqGksgrwmo9vJ6+nQ+1gQWLlzYrl27X//615GXu+yyyzrrrDNo0KCkF17iGwiR9PDDDyfIqu+z7777btTUo48+Gi5ceumlX3/99XPPPfeLcF59nFL9q87+4vzzz582bVpUEYmGUCORSaxFPrKpmUEaIhAT3eaUwpqWqNvjjz9+1qxZp5122hNPPIHa411e08ySfCewfPnyum7UcONx5DYMw3z++edfeOGFvn37tm/fntuVm5arpMggmHmUgAQyREC1lyGwNpt/BHr37n3FFVckReOaM4yRI0fecMMNCD6iF7SD6OnUqRMyi5dclHjt8fKrrKxMFGQYZy4tWrSIHseOHXvttddut912wbek7ihEknbp0mW//fYjHILbSMMkzzmlMKki4ZPLLrvsiy++gCSXeMc/9dRTxPkYO6emYibA9wkfAHwCAaFXr14E8+JzVxB3HDJkyOmnn45vqSYeEz6oeBy4+VOtq70EMkjgh02r9n7Iw7MiJkDUoXv37i1btkwjAzTcAw88gOAbOHAgymnixInILF5ySCiOdMTebtu2bdnnIp/RhIAjMocPvJxQcuQ5kl9//fXJk7hErI6IHb49+eSTQYYS8OMN/c0334RLmEUJSwoTfWav7cwzz0Te8SKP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)
