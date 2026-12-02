/** 与 AlphaForge API 契约一一对应（生产环境由 scripts/gen_types.py 从 OpenAPI 生成）。 */

export interface ApiEnvelope<T> {
  code: number
  msg: string
  data: T
  traceId?: string
}

export interface Quote {
  code: string
  name: string
  price: number
  prev_close: number
  change: number
  change_pct: number
  open: number
  high: number
  low: number
  volume: number
  amount: number
  turnover_rate: number
  industry: string
  board: string
  /** 板块键：sh_main / sz_main / gem / star / bse，与购买权限共用一套键 */
  board_key: string
  is_st: boolean
  float_mv: number
}

/** /market/live 的一条报价
 *
 * 是 `Quote` 的「部分 + 实时状态」：价格、成交这些走实时源，
 * PE / ROE / 行业 / 流通市值仍来自库里同步时的截面（一天只变一次）。
 * `live=false` 表示这一条没能拿到实时值，界面必须按「收盘价」展示。
 */
export interface LiveQuote extends Partial<Quote> {
  code: string
  name?: string
  live?: boolean
  /** 上游取数失败、退回上一次成功值时为 true，`age` 是它的年龄（秒） */
  stale?: boolean
  age?: number
  suspended?: number
  /** 行情源给的本地时间，`YYYY-MM-DD HH:MM:SS` */
  ts?: string | null
}

export type MarketSession =
  | 'pre'
  | 'auction'
  | 'open'
  | 'break'
  | 'closed'
  | 'weekend'
  | 'holiday'

export interface LiveResponse {
  items: LiveQuote[]
  indices?: IndexQuote[]
  as_of: string
  session: MarketSession
  session_label: string
  is_live: boolean
  /** 至少一条是实时值（而不是退回的库内收盘价） */
  streaming: boolean
}

export interface Bar {
  date: string
  open: number
  high: number
  low: number
  close: number
  volume: number
  amount: number
  turnover: number
  main_net: number
  /** 当日临时 K 线：日线源未发当日数据时，用实时报价补的一根（未入库） */
  provisional?: boolean
}

export interface IndicatorSet {
  ma5?: (number | null)[]
  ma10?: (number | null)[]
  ma20?: (number | null)[]
  ma60?: (number | null)[]
  macd?: { dif: (number | null)[]; dea: (number | null)[]; hist: (number | null)[] }
  kdj?: { k: (number | null)[]; d: (number | null)[]; j: (number | null)[] }
  rsi6?: (number | null)[]
  rsi12?: (number | null)[]
  boll?: { mid: (number | null)[]; upper: (number | null)[]; lower: (number | null)[] }
  atr14?: (number | null)[]
}

export interface Zone {
  low: number
  high: number
  confidence?: number
  method?: string
  condition?: string
}

export interface Tranche {
  price: number
  pct: number
  shares: number
}

/** 计划卡的执行剧本：一步一句，按「几点做什么」排时间顺序 */
export interface PlanStep {
  /** 时间点：09:25 竞价 / 09:30 开盘 / 盘中 / 每日收盘 / 第 N 个交易日 */
  time: string
  text: string
  /** 语义配色：brand 买入、up 止盈、down 止损、warn 减仓、flat 观察 */
  tone: string
}

export interface PlanCard {
  plan_id: string
  code: string
  name: string
  industry: string
  /** 上市板原始值：主板 / 创业板 / 科创板 / 北交所 */
  board?: string
  /** 上市板单字 tag：沪 / 深 / 创 / 科 / 北——主板要再分沪深，卡片上一眼区分 */
  board_tag?: string
  strategy_id: string
  strategy_name: string
  signal_type: string
  signal_label: string
  status: string
  status_label: string
  as_of: string
  executable_from: string
  ref_price: number
  zones: {
    watch: Zone
    entry: Zone
    add: Zone
    target: Array<Zone & { level: string; ratio: number }>
    stop: Zone
  }
  sizing: {
    risk_per_trade_pct: number
    shares: number
    weight_pct: number
    max_loss: number
    tranches: Tranche[]
  }
  rr: number
  confidence: number
  invalidation: string[]
  time_stop_days: number
  reason: { positive: string[]; negative: string[] }
  /** 选股排名与得分：候选取自选股结果时，排名说明它在候选中排第几 */
  rank?: number | null
  score?: number | null
  /** 明日开盘怎么下手。只有模拟盘会真挂单的卡才有，信号页的参考卡为空 */
  playbook?: PlanStep[]
}

/**
 * 公司概况：抽屉里「这家公司干啥的、属于哪个板块」。
 *
 * `source` 是数据来源标记——本地兜底时只有 board / industry / concepts，
 * 上游拉到 F10 后才有 main_business 与 profile。
 */
export interface StockProfile {
  code: string
  found: boolean
  name?: string
  board_tag: string
  board_name: string
  industry: string
  concepts: string[]
  main_business: string
  profile: string
  em_industry: string
  csrc: string
  scope: string
  found_date: string
  reg_capital: string
  website: string
  source: string
  stale: boolean
  updated?: string
}

/** 计划卡的候选来源：策略、股票池、匹配数——让「这批卡从哪来」写在标题边上 */
export interface PlanSource {
  strategy_id: string
  strategy_name: string
  as_of: string | null
  universe: string
  universe_size: number
  matched_count: number
  top_n: number
  notice?: string | null
  /** 这批计划卡是在哪个购买权限范围内选出来的 */
  board_filter?: BoardFilter
}

/** 已移除的计划卡快照（不存点位，恢复时重算） */
export interface DismissedPlan {
  plan_id: string
  code: string
  name: string
  strategy_name: string
  signal_label: string
  status_label: string
  as_of: string
  removed_at: string
}

export interface BarsResponse {
  symbol: { code: string; name: string; industry: string; board: string }
  freq: string
  adjust: string
  bars: Bar[]
  indicators: IndicatorSet
  plans: PlanCard[]
  quote: Quote
}

export interface MinuteResponse {
  code: string
  prev_close: number
  times: string[]
  prices: number[]
  avg: number[]
  volumes: number[]
  quote: Quote
}

/** 筹码分布（成本分布）。levels 已按 weight 归一化成占比 %。 */
export interface ChipResponse {
  code: string
  available: boolean
  reason?: string
  price: number
  float_shares: number
  days: number
  range: [string, string]
  levels: { price: number; weight: number }[]
  peak: number
  peak_weight: number
  avg_cost: number
  /** 现价以下的筹码占比，即「获利盘」 */
  profit_ratio: number
  /** 90% 筹码所在区间 */
  cost90: [number, number]
  /** 集中度 %，越小越集中 */
  concentration: number
}

export interface Tick {
  time: string
  price: number
  volume: number
  amount: number
  side: 'buy' | 'sell' | 'mid'
}

export interface TickResponse {
  items: Tick[]
  prev_close: number
  available: boolean
  /** true = 上游逐笔拿不到，退回分钟聚合，side 无意义 */
  approx?: boolean
  source?: string
}

export interface MarketOverview {
  trade_date: string
  /** 快照时间。有值说明上面这组涨跌家数来自盘中实时快照，不是收盘截面 */
  live_ts?: string | null
  up: number
  down: number
  flat: number
  limit_up: number
  limit_down: number
  amount: number
  index: { code: string; name: string; value: number; change_pct: number; change: number }
  indices: IndexQuote[]
  temperature: TemperatureBrief
  /** 全市场标的数量 */
  total?: number
}

/** 单个指数快照（7 大指数统一结构） */
export interface IndexQuote {
  code: string
  name: string
  kind?: string
  value: number
  change: number
  change_pct: number
  chg5: number
  chg20: number
  chg60: number
  /** 成分股成交额合计，亿元 */
  amount: number
  up: number
  down: number
  flat: number
  members: number
  top: { code: string; name: string; change_pct: number } | null
  /** 是否有官方成分表。false 时只展示指数自身，不渲染涨跌家数与领涨股 */
  has_constituents: boolean
  spark: number[]
  ts?: string | null
}

/** 全球指数：不落库、不提供区间动量，只有「此刻的点位与当日涨跌」 */
export interface GlobalIndex {
  code: string
  name: string
  /** 地图标签用的短名（「富时100」「KOSPI」），全名放不下的位置才用得到 */
  short: string
  /** 美洲 / 欧洲 / 亚太 / 汇率 */
  region: string
  /** 「美国 · 纽约」这类交易所所在地，用于卡片副标题 */
  place: string
  /** 交易所坐标；美元指数没有坐标，为 null */
  lat: number | null
  lon: number | null
  value: number
  prev_close: number
  change: number
  change_pct: number
  /** 这条行情自己的时刻，不是请求时刻 */
  ts: string
  /** 上游这次没取到，值是上一轮的 */
  stale: boolean
}

export interface GlobalIndexBook {
  items: GlobalIndex[]
  /** 全部条目里最新的一条行情时刻 */
  as_of: string
  /** 上游本次缺失的指数数量 */
  missing: number
}

export interface TemperaturePart {
  key: string
  label: string
  weight: number
  raw: string
  score: number
}

export interface TemperatureBrief {
  score: number
  label: string
  advice: string
  parts: TemperaturePart[]
}

export interface Temperature extends TemperatureBrief {
  trade_date: string
  up: number
  down: number
  flat: number
  limit_up: number
  limit_down: number
  amount: number
  amount_ratio: number
  above_ma20_ratio: number
  bands: Array<{ max: number; label: string; advice: string }>
}

export interface IndexDetail extends IndexQuote {
  series: Array<{ date: string; value: number; change_pct: number }>
  /** 成分总数。成分表缺失时为 0 */
  constituent_total?: number
  constituents: Array<{
    code: string
    name: string
    industry: string
    price: number
    change_pct: number
    float_mv: number
  }>
  /** 跌幅榜。由接口按 change_pct 升序单独取，不能拿 constituents 尾部充当 */
  laggards?: Array<{
    code: string
    name: string
    industry: string
    price: number
    change_pct: number
    float_mv: number
  }>
}

export interface WatchGroup {
  id: string
  name: string
  codes: string[]
  count: number
  avg_change_pct: number
  items: Quote[]
}

export interface Holding {
  code: string
  name: string
  industry: string
  strategy: string
  shares: number
  sellable: number
  cost: number
  price: number
  change_pct: number
  market_value: number
  pnl: number
  pnl_pct: number
  day_pnl: number
  open_date: string
  weight: number
  stop: number
  dist_stop_pct: number | null
}

/** 计划卡挂出、等下一个开盘成交的委托（/portfolio/summary 的 pending） */
export interface PendingOrder {
  code: string
  name: string
  kind: 'ENTRY' | 'ADD' | 'TRIM'
  kind_label: string
  shares: number
  reason: string
  strategy: string
  created: string
}

export interface AccountSummary {
  nav: number
  market_value: number
  cash: number
  position_ratio: number
  day_pnl: number
  day_pnl_pct: number
  total_pnl: number
  total_pnl_pct: number
  holdings_count: number
}

/** /market/search：代码、名称、行业、拼音
 *
 * `price` / `change_pct` 来自 factor 表的 LEFT JOIN，真实行情下**允许为空**——
 * 次新股没上市满 60 日、退市股没有当日因子，都不该从搜索结果里消失，
 * 只是价格位显示「—」。这两个字段以前写成必填，前端于是敢直接 `.toFixed()`，
 * 结果一次空值就把整个弹窗渲染打崩了。
 */
export interface SearchHit {
  code: string
  name: string
  industry: string | null
  board: string | null
  price: number | null
  change_pct: number | null
}

/** /sys/meta：产品信息 + 当前账户身份 */
export interface SysMeta {
  product: string
  version: string
  data_source: string
  disclaimer: string
  account: {
    name: string
    mode: string
    cash: number
  }
  modules: Array<{ code: string; name: string; status: string }>
}

export interface Performance {
  total_return: number
  annual_return: number
  volatility: number
  max_drawdown: number
  max_drawdown_days: number
  sharpe: number
  sortino: number
  calmar: number
}

export interface PortfolioMeta {
  trade_date: string | null
  live: boolean
  live_as_of: string | null
  paper_stale: boolean
  stale_accounts: string[]
}

export interface PortfolioAccountBrief {
  id: string
  name: string
  last_run: string | null
  is_stale: boolean
  nav: number
  cash: number
  market_value: number
  pnl: number
  pnl_pct: number
  positions: number
  orders: number
}

export interface PortfolioResponse {
  summary: AccountSummary
  holdings: Holding[]
  pending: PendingOrder[]
  industry_alloc: Array<{ name: string; value: number; weight: number }>
  equity_curve: Array<{ date: string; value: number }>
  performance: Performance
  accounts?: PortfolioAccountBrief[]
  meta?: PortfolioMeta
}

export interface EquityResponse {
  curve: Array<{ date: string; value: number; nav: number }>
  benchmark: Array<{ date: string; value: number }>
  performance: Performance
}

export interface Trade {
  id?: string
  code: string
  name: string
  side: 'BUY' | 'SELL'
  price: number
  shares: number
  amount: number
  fee: number
  tax: number
  trade_date: string
  /** 成交时刻 HH:mm；盘中触发止损那类日线给不出分钟，为空串 */
  trade_time?: string
  /** 成交那一格按开盘价算的涨幅（相对昨收），成交日不在库时为空 */
  change_pct?: number | null
  note?: string
  strategy?: string
  pnl?: number | null
  pnl_pct?: number | null
}

export interface TradeStats {
  trade_count: number
  closed_count: number
  win_rate: number
  realized_pnl: number
  total_fee: number
  total_tax: number
  cost_ratio: number
}

export interface FactorItem {
  key: string
  label: string
  raw: number
  z: number
  weight: number
  contribution: number
  desc: string
}

export interface FieldMeta {
  key: string
  label: string
  unit: string
  kind: 'num' | 'bool' | 'cat'
  desc: string
  group: string
  ops: string[]
  direction: number
  direction_hint: string
  aliases: string[]
  /** 分类字段的可选值（行业 / 板块），由后端从演示池推导 */
  options: string[]
  /** 是否可参与因子加权（策略编辑器据此渲染权重滑杆） */
  weightable: boolean
}

/** 一条筛选条件。label 由后端生成，前端不再自己拼中文 */
export interface Condition {
  field: string
  op: string
  /** 组节点（field 为 any / all）的 value 是子条件数组 */
  value: number | string | boolean | number[] | Condition[]
  label: string
}

export interface SortSpec {
  by: string
  desc: boolean
  label?: string
  implied?: boolean
}

export interface StrategySpec {
  id: string
  name: string
  desc: string
  weights: Record<string, number>
  filters: Condition[]
  sort: SortSpec | null
  top_n: number
  max_per_industry: number
  exclude_st: boolean
  builtin?: boolean
  created_at?: string
  updated_at?: string
}

export interface StrategyPayload {
  name: string
  desc: string
  weights: Record<string, number>
  filters: Array<{ field: string; op: string; value: Condition['value'] }>
  sort: { by: string; desc: boolean } | null
  top_n: number
  max_per_industry: number
  exclude_st: boolean
}

export interface AiParse {
  raw: string
  filters: Condition[]
  weights: Record<string, number>
  sort: SortSpec | null
  top_n: number | null
  exclude_st: boolean
  max_per_industry: number
  unresolved: string[]
  summary: string
  suggested_name: string
  engine: string
}

export interface CandidateHit {
  field: string
  label: string
  op: string
  target: unknown
  value: number | boolean | string
  unit: string
}

export interface Candidate {
  rank: number
  code: string
  name: string
  industry: string
  board: string
  /** 上市板单字 tag：沪 / 深 / 创 / 科 / 北 */
  board_tag?: string
  score: number
  price: number
  change_pct: number
  atr: number
  ma20: number
  factors: FactorItem[]
  reason: { positive: string[]; negative: string[] }
  /** 条件筛选模式下命中的条件及实际值 */
  hits: CandidateHit[]
  /** 当前排序依据的取值 */
  rank_value: number
}

export interface SelectResult {
  strategy_id: string
  strategy_name: string
  mode: 'factor' | 'filter' | 'hybrid'
  as_of: string
  universe: string
  universe_size: number
  top_n: number
  items: Candidate[]
  weights: Record<string, number>
  filters: Condition[]
  sort: SortSpec
  matched_count: number
  max_per_industry: number
  exclude_st: boolean
  rank_hint: string
  /** 策略层面的停手理由（情绪闸门等）。非空时「没选出票」不是条件太严 */
  notice?: string | null
  /** 选股池的购买权限口径：applied=false 表示这次没按权限过滤（纯研究） */
  board_filter?: BoardFilter
  parsed?: AiParse
}

/** 购买权限对候选池的影响：allowed 是已开通板块名，blocked 是被挡掉的只数 */
export interface BoardFilter {
  applied: boolean
  allowed: string[]
  blocked: number
}

export type Strategy = StrategySpec

export interface SectorFlow {
  name: string
  net_inflow: number
  amount: number
  net_ratio: number
  change_pct: number
  count: number
  rank: number
}

export interface OverviewData {
  market: MarketOverview
  account: AccountSummary
  performance: Performance
  equity: Array<{ date: string; nav: number }>
  benchmark: Array<{ date: string; value: number }>
  /** 次日开盘要执行的买/卖委托，与持仓页 pending 同源 */
  tomorrow?: {
    as_of: string | null
    buys: PendingOrder[]
    sells: PendingOrder[]
  }
  plans: PlanCard[]
  plan_source?: PlanSource
  plan_stats: {
    total: number
    pending: number
    triggered: number
    dismissed?: number
    buy_count?: number
    sell_count?: number
  }
  sector_flow_top: SectorFlow[]
  sector_flow_bottom: SectorFlow[]
  industry_alloc: Array<{ name: string; value: number; weight: number }>
  holdings: Holding[]
  alerts: Array<{ level: string; title: string; detail: string }>
  trade_date: string
  meta?: PortfolioMeta
}

export interface RiskCheckResult {
  passed: boolean
  nav: number
  amount: number
  single_weight_after: number
  industry_weight_after: number
  gross_after: number
  /** 标的所属板块键，与 UserProfile.boards 的键一致 */
  board: string
  board_allowed: boolean
  fee: TradeFee
  events: Array<{ rule: string; level: string; detail: string; action: string }>
  limits: Record<string, number>
}

/** 一笔成交的费用拆解，用于设置里的试算与风控卡展示 */
export interface TradeFee {
  amount: number
  commission: number
  stamp: number
  transfer: number
  total: number
  /** 合计费率，单位为万分之 */
  rate: number
}

/** /sys/profile：当前账户的个人设置 */
export interface UserProfile {
  account_name: string
  /** 佣金费率，小数形式（0.00025 = 万分之 2.5） */
  commission_rate: number
  commission_min: number
  stamp_tax_rate: number
  transfer_fee_rate: number
  slippage_bps: number
  boards: Record<string, boolean>
}

export interface BoardMeta {
  key: string
  label: string
  hint: string
}

export interface ProfileResponse {
  profile: UserProfile
  boards: BoardMeta[]
  defaults: UserProfile
}

// ---------------------------------------------------------------- 登录
/** 登录态。会话本体是 HttpOnly Cookie，前端只知道「是谁、要不要改密」 */
export interface AuthStatus {
  authenticated: boolean
  username: string
  /** 首次登录（内置默认密码）时为 true，必须改密后才能进工作台 */
  must_change: boolean
  session_days: number
  /** 服务端用 AF_AUTH_DISABLED 关掉了守卫（本地工装模式） */
  auth_disabled: boolean
}

export interface LoginResult {
  username: string
  must_change: boolean
}

// ---------------------------------------------------------------- 数据层
/** 本地库状态：有没有数据、同步到哪天、最近跑了哪些任务 */
export interface DataStatus {
  db_path: string
  db_size_mb: number
  tables: Record<string, number>
  trade_date: string | null
  symbols: number
  last_sync: string | null
  universe_sync: string | null
  daily_sync: string | null
  factor_sync: string | null
  /** 因子表是否已生成。false 时选股、温度、榜单都没得算 */
  ready: boolean
  runs: Array<{ step: string; status: string; finished: string | null; rows: number; note: string | null }>
  sync: SyncState
}

/** 同步进度：overall 画总条，done/total 说清在抓第几只，eta 是外推剩余秒数 */
export interface SyncState {
  running: boolean
  only: string | null
  workers: number | null
  step: string | null
  label?: string | null
  message: string | null
  done: number
  total: number
  percent: number
  overall: number
  steps_done: number
  steps_total: number
  started_at: string | null
  finished_at: string | null
  elapsed: number
  eta: number | null
  result: unknown
  error: string | null
}

/** 数据来源与口径说明 */
export interface DataSourceInfo {
  sources: Array<{ name: string; role: string; host: string }>
  notes: string[]
}

// --------------------------------------------------------------- 策略实验室
/** 回测指标。字段口径见 `alphaforge_core.metrics` 与 `engine.backtest._trade_stats` */
export interface LabMetrics {
  total_return: number
  annual_return: number
  volatility: number
  max_drawdown: number
  max_drawdown_days: number
  sharpe: number
  sortino: number
  calmar: number
  trade_count: number
  closed_count: number
  win_count: number
  loss_count: number
  win_rate: number
  avg_win: number
  avg_loss: number
  profit_factor: number
  avg_hold_days: number
  realized_pnl: number
  total_fee: number
  total_tax: number
  turnover: number
  /** 平均仓位 = 股票市值 / 净值。Calmar 对低仓位有系统性偏袒，这个数必须露出来 */
  avg_exposure: number
  final_nav: number
  trade_total: number
  benchmark_return: number | null
  excess_return: number | null
  fill_rule: string
}

/** 被摘掉的权重：估值为代表的「无历史序列」字段，附原因 */
export interface LabDroppedWeight {
  key: string
  label: string
  weight: number
  reason: string
}

export interface LabBacktest {
  strategy_id: string
  strategy_name: string
  available: boolean
  as_of: string
  saved_at?: string
  period: { start: string | null; end: string | null; days: number }
  universe: { pool: number; universe_size: number; min_amount: number; note: string }
  params: {
    top_n: number
    max_per_industry: number
    stop_atr: number
    tp1_atr: number
    tp2_atr: number
    time_stop: number
    rebalance: number
    capital: number
  }
  weights: Record<string, number>
  dropped: LabDroppedWeight[]
  metrics: LabMetrics
  equity: Array<{ date: string; value: number; benchmark: number | null }>
  trades: LabTrade[]
  positions: LabPosition[]
  notes: string[]
}

export interface LabTrade {
  id: string
  code: string
  name: string
  side: 'BUY' | 'SELL'
  date: string
  price: number
  shares: number
  amount: number
  fee: number
  tax: number
  pnl: number | null
  pnl_pct: number | null
  hold_days: number
  reason: string
}

export interface LabPosition {
  code: string
  name: string
  industry: string
  shares: number
  cost: number
  price: number
  pnl: number
  pnl_pct: number
  stop: number
  tp1: number
  tp2: number
  tp1_done: boolean
  hold_days: number
}

/** 计划卡次日撮合对照（账户 execution 里的一日） */
export interface LabExecutionRow {
  code: string
  name: string
  kind: string
  kind_label: string
  plan_price: number | null
  fill_price: number | null
  shares: number
  adverse_bps: number | null
  status: '成交' | '未成交' | string
  reason: string
}

export interface LabExecutionDay {
  date: string
  order_count: number
  filled_count: number
  fill_rate: number | null
  avg_adverse_bps: number | null
  rows?: LabExecutionRow[]
  missed?: LabExecutionRow[]
  skips?: Array<{ code: string; bucket?: string; reason: string }>
}

/** 模拟盘账户摘要 */
export interface LabPaper {
  id: string
  name: string
  strategy_id: string
  generation: number
  params: Record<string, number>
  last_run: string | null
  started_at: string | null
  is_stale: boolean
  summary: {
    nav: number
    capital: number
    cash: number
    market_value: number
    pnl: number
    pnl_pct: number
    position_ratio: number
    holdings_count: number
  }
  statistics: {
    trade_count: number
    closed_count: number
    win_rate: number
    realized_pnl: number
    total_fee: number
  }
  positions: Array<LabPosition & { last?: number }>
  orders: Array<{ code: string; name: string; reason: string; created: string; atr: number }>
  plans: LabPlanCard[]
  equity: Array<{ date: string; value: number }>
  trades: LabTrade[]
  /** 计划卡撮合流水：成了哪些、被 gap/一字板挡了哪些 */
  execution?: LabExecutionDay[]
  log: string[]
}

/** 实验室里的计划卡：在标准计划卡上补「现价走到哪一步」与所属策略 */
export interface LabPlanCard extends PlanCard {
  atr?: number
  plan_date?: string
  live_status?: string
  live_price?: number | null
  /** 现价距止损上沿的百分比（负数为下方空间），逐票变化，是这张卡的风险成本 */
  stop_distance_pct?: number | null
  /** 这张卡到底有没有真的挂出委托：待明日开盘成交 / 加仓 / 减仓 / 已持有 / 仅备选 */
  order_state?: string
  /** 与 order_state 配套的配色：brand 表示真挂了单，flat 表示没挂 */
  order_tone?: string
  /** 挂单动作：ENTRY 建仓 / ADD 加仓 / TRIM 减仓。只有 ENTRY·ADD·TRIM 才是真委托 */
  order_kind?: string
  /** 这张委托的股数。加仓/减仓是**增量**，不等于 sizing.shares（那是总计划仓位） */
  order_shares?: number
  /** 建仓触发条件的人话说明。区间带策略（弱转强）买点看次日高开幅度，不是 ATR 建仓区 */
  entry_rule?: string
  /**
   * 经验库复核结果：模型读了历史复盘后给这张卡的裁决。
   * 只有 verdict=skip 时才真的不挂单，`reason` 就是它引用的那条经验。
   */
  llm?: { verdict?: string; reason?: string }
  strategy_generation?: number
}

export interface LabEvolutionBrief {
  score: number | null
  baseline: number | null
  elapsed: number | null
  saved_at: string | null
  history: LabEvoGeneration[]
  /** 样本外验证：最后一段没参与搜索的交易日里，进化后 vs 原始策略 */
  holdout?: LabHoldout | null
  /** 该不该真把参数换上去：样本外 edge + 连续两次一致 + 风控门槛 */
  adoption?: LabAdoption | null
}

/** 采纳门槛的一项判定 */
export interface LabAdoptionCheck {
  key: string
  label: string
  pass: boolean
  value: string | number
}

/** 进化结果该不该采纳 */
export interface LabAdoption {
  action: 'adopt' | 'hold'
  reason: string
  checks: LabAdoptionCheck[]
  edge: number
  level: string
}

/** 模拟盘是否达到「可小仓实盘」毕业门槛 */
export interface LabGraduation {
  ready: boolean
  action: 'ready' | 'simulate'
  reason: string
  checks: LabAdoptionCheck[]
  metrics?: {
    days: number
    closed_count: number
    win_rate: number
    pnl_pct: number
    max_drawdown: number
    position_ratio: number
  }
}

/** 每一代的最优个体：得分与它那一次回测的关键指标 */
export interface LabEvoGeneration {
  generation: number
  /** 这一代自己最好的个体 */
  best_score: number
  /** 累计最优：曲线该看这条，逐代最优会上下跳 */
  sofar_score?: number
  mean_score: number
  best?: {
    score: number
    total_return: number | null
    annual_return: number | null
    max_drawdown: number | null
    volatility: number | null
    sharpe: number | null
    calmar: number | null
    win_rate: number | null
    closed_count: number | null
    turnover: number | null
    avg_exposure?: number | null
  }
}

/** 样本外验证：最后一段没参与搜索的交易日，进化后 vs 原始策略 */
export interface LabHoldout {
  start: string
  end: string
  days: number
  baseline: NonNullable<LabEvoGeneration['best']>
  best: NonNullable<LabEvoGeneration['best']>
  edge: number
  /** win / tie / loss：按分差大小分三档，不把噪声判成胜负 */
  level?: 'win' | 'tie' | 'loss'
  verdict?: string
  kept: boolean
}

export interface LabStrategyRow {
  id: string
  name: string
  desc: string
  builtin: boolean
  spec: {
    weights: Record<string, number>
    filters: Array<Record<string, unknown>>
    sort: Record<string, unknown> | null
    top_n: number
    max_per_industry: number
    exclude_st: boolean
    time_stop?: number
    stop_atr?: number
    tp1_atr?: number
    tp2_atr?: number
    gap_band?: number[] | null
    market_ma?: number
    weak_participate?: boolean
    allow_add?: boolean
    pool_limit_min?: number
    pool_limit_max?: number
    sent_min_top?: number
    gap_gate?: boolean
    weak_huddle?: boolean
    leader_escape?: boolean
  }
  generation: number
  started: boolean
  paper: {
    summary: LabPaper['summary']
    statistics: LabPaper['statistics']
    last_run: string | null
    is_stale: boolean
    regime?: RegimeState | null
    plans: number
    orders: number
  } | null
  backtest: {
    available: boolean
    as_of: string
    saved_at?: string
    period: LabBacktest['period']
    params: LabBacktest['params']
    weights: Record<string, number>
    dropped: LabDroppedWeight[]
    notes: string[]
    metrics: LabMetrics
    equity: Array<{ date: string; value: number; benchmark: number | null }>
  } | null
  evolution: LabEvolutionBrief | null
  graduation: LabGraduation
}

export interface LabOverview {
  as_of: string | null
  ready: boolean
  stats: {
    strategies: number
    started: number
    avg_win_rate: number | null
    best_calmar: number | null
    paper_nav: number
    paper_pnl: number
    plan_count: number
    graduated?: number
  }
  strategies: LabStrategyRow[]
  plans: LabPlanCard[]
  notes: string[]
}

/** 进化任务进度（后台线程状态机） */
export interface LabEvolveState {
  running: boolean
  strategy: string | null
  name: string | null
  generation: number
  of: number
  done: number
  total: number
  percent: number
  best: Record<string, number | null> | null
  started_at: string | null
  finished_at: string | null
  elapsed: number
  eta: number | null
  applied?: boolean
  result: {
    strategy_id: string
    strategy_name: string
    available: boolean
    best: { genome: LabGenome; score: number; metrics: Record<string, number | null> }
    baseline: { genome: LabGenome; score: number; metrics: Record<string, number | null> }
    history: Array<{ generation: number; best_score: number; mean_score: number }>
    notes: string[]
    elapsed: number
  } | null
  error: string | null
}

/** 基因组：6 个因子权重 + 6 个结构参数 */
export interface LabGenome {
  weights: Record<string, number>
  top_n: number
  max_per_industry: number
  stop_atr: number
  tp1_atr: number
  tp2_atr: number
  time_stop: number
  /** 已废弃：进场改成每天补空缺仓位后不再是可调项。留着是为了兼容旧存档。 */
  rebalance?: number
}


/* ---------------------------------------------------------------- 市场热点 */

/** 热点板块。行业与概念共用同一形状，`kind` 区分来源。 */
export interface HotSector {
  code: string
  name: string
  kind: 'industry' | 'concept'
  /** 综合热度 0–100，退潮相位的已经被扣过分 */
  heat: number
  /** 启动 / 加速 / 高潮 / 退潮 / 震荡；盘中不判相位，为 null */
  phase: string | null
  /** 连涨天数 */
  streak: number
  /** 近 5 日阳线占比 % */
  win_rate: number
  /** 当前窗口涨幅（绝对值，用户看的就是这个） */
  window_pct: number | null
  /** 相对同类板块中位数的超额，排序真正用的是它 */
  rel_pct?: number | null
  pct_1d: number | null
  pct_3d?: number | null
  pct_5d?: number | null
  pct_10d?: number | null
  pct_20d?: number | null
  /** 概念板块没有这几项，是 null 而不是 0 */
  limit_up?: number | null
  main_net?: number | null
  volratio?: number | null
  adv_ratio: number
  /** 板块内上涨家数 */
  up: number
  count: number
  lead?: string
  lead_code?: string
  lead_pct?: number
  /** 盘中自算的横截面，口径与收盘不同（市值加权 + 当日单根） */
  approx?: boolean
  leaders?: Array<{ name: string; code: string; boards: number; seal_fund: number }>
}

/** 涨停板池里的一只龙头股 */
export interface HotLeader {
  code: string
  name: string
  price: number
  change_pct: number
  amount: number
  float_mv: number
  turnover: number
  /** 连板数，1 = 首板 */
  boards: number
  first_seal: string
  last_seal: string
  seal_fund: number
  broken: number
  industry: string
  stat_days: number
  stat_count: number
  score: number
}

/** 炒作主线：由当日涨停原因聚合出的一个题材 */
export interface HotLine {
  name: string
  /** 该题材当日涨停家数 */
  count: number
  /** 其中连板（2 板及以上）家数，代表接力意愿 */
  continuous: number
  /** 题材内最高板数 */
  boards: number
  /** 最高板的原文，如「10天6板」 */
  high: string
  /** 行业催化，最多两条。本地推不出来，来自上游 */
  reasons: string[]
  leaders: Array<{
    code: string
    name: string
    boards: number
    high: string
    change_pct: number
    /** 该票的涨停原因原文，如「HBM检测+半导体设备+三星供货」 */
    reason: string
  }>
}

export interface HotLines {
  /** 取的是哪一天：盘中是今天，收盘后是库里的最新交易日 */
  date: string | null
  available: boolean
  /** 当日涨停总数 */
  total?: number
  items: HotLine[]
}

/** 每日涨停榜里的一只票 */
export interface LimitUpStock {
  code: string
  name: string
  /** 上市板单字 tag：沪 / 深 / 创 / 科 / 北 */
  board_tag: string
  /** 完整说法：上交所主板 / 创业板 … */
  board_name: string
  price: number
  change_pct: number
  /** 成交额（亿元） */
  amount: number
  float_mv: number
  turnover: number
  boards: number
  boards_label: string
  first_seal: string
  last_seal: string
  /** 封单金额（亿元） */
  seal_fund: number
  broken: number
  industry: string
  stat_days: number
  stat_count: number
  score: number
}

export interface LimitUpTier {
  boards: number
  label: string
  count: number
  items: LimitUpStock[]
}

/** /market/limit-up：按连板数分层的每日涨停 */
export interface LimitUpBoard {
  date: string | null
  available: boolean
  /** true = 上游空，退回本地因子表（无封单/首封） */
  local: boolean
  total: number
  max_boards: number
  down_total?: number
  summary: Array<{ boards: number; label: string; count: number }>
  tiers: LimitUpTier[]
  items: LimitUpStock[]
}

/** 短线异动的一条信号 */
export interface AnomalyItem {
  code: string
  name: string
  /** 上市板单字 tag：沪 / 深 / 创 / 科 / 北 */
  board_tag: string
  /** 完整说法：上交所主板 / 创业板 … */
  board_name: string
  kind: 'surge' | 'limit_down' | 'large_buy'
  title: string
  price: number
  change_pct: number
  delta_pct: number
  /** 成交额（亿元） */
  amount: number
  delta_amount: number
  turnover: number
  industry: string
  score: number
  detail: string
    /** 快速大单为逐笔近似，非 Level-2 */
  approx: boolean
  /** 命中的拉升窗口（秒），仅 surge 有 */
  window?: number
}

/** 异动流水里的一条：多一个发生时间 */
export interface AnomalyEvent extends AnomalyItem {
  ts: number
  /** HH:MM:SS */
  at: string
}

/** /market/anomaly */
export interface AnomalyBoard {
  as_of: string | null
  session: string
  session_label: string
  live: boolean
  /** 秒级差分间隔 */
  scan_gap: number
  /** 全市场网格间隔（秒） */
  grid_gap?: number
  /** 网格覆盖的股票数 */
  grid_size?: number
  /** 网格最近一次刷新时间 HH:MM:SS */
  grid_ts?: string | null
  /** 后台常驻扫描的状态 */
  scanner?: {
    running: boolean
    ticks: number
    grid: number
    events: number
    error: string
  }
  /** 本轮盯住的热门板块 */
  sectors?: Array<{ kind: string; key: string; name: string; count: number }>
  available: boolean
  summary: {
    surge: number
    large_buy: number
    limit_down: number
    total: number
  }
  items: AnomalyItem[]
  /** 今日已记录的异动（按时间倒序），页面打开前发生的也在里面 */
  history?: AnomalyEvent[]
}

/** 板块成分股的一行当日行情 */
export interface SectorStock {
  code: string
  name: string
  change_pct: number
  /** 成交额（亿元），与板块榜同口径 */
  amount: number
  /** 流通市值（亿元） */
  float_mv: number
  limit_up: boolean
}

export interface SectorStocks {
  date: string | null
  total: number
  items: SectorStock[]
}

export interface HotspotData {
  trade_date: string | null
  window: number
  /** 盘中为 true：板块榜是实时自算的，只有一个窗口（今日） */
  live?: boolean
  /** 盘中快照时间 HH:MM:SS */
  as_of?: string | null
  sectors: HotSector[]
  industry: HotSector[]
  concept: HotSector[]
  /** 概念板块已经攒了几个交易日的快照，1 表示还没有历史；盘中为 null */
  concept_days: number | null
  leaders: {
    date: string
    total: number
    top: HotLeader[]
    by_sector: Record<string, HotLeader[]>
    /** 炸板率 %，越高说明封板越不结实 */
    broken_rate: number
    max_boards: number
    available: boolean
    down_total: number
    /** true 表示上游取不到，改用日线回溯：没有封单资金与首封时间 */
    local?: boolean
  }
  breadth: {
    up: number | null
    down: number | null
    limit_up: number | null
    limit_down: number | null
    amount: number | null
  }
  advice?: string
}

/** 龙虎榜：金额统一亿元 */
export interface LhbSummary {
  count: number
  listings: number
  net_buy: number
  net_sell: number
  net_total: number
  inst_net: number
  north_net: number
  hot_net: number
  dept_net: number
}

export interface LhbSectorStock {
  code: string
  name: string
  net_amt: number
  change_pct: number | null
}

export interface LhbSector {
  name: string
  net_amt: number
  count: number
  stocks: LhbSectorStock[]
}

export interface LhbStock {
  code: string
  name: string
  industry: string
  reason: string
  close: number | null
  change_pct: number | null
  net_amt: number
  buy_amt: number
  sell_amt: number
  deal_amt: number
  net_ratio: number | null
  deal_ratio: number | null
  turnover: number | null
  traders: string[]
}

export interface LhbData {
  date: string | null
  available: boolean
  dates: string[]
  summary: LhbSummary
  sectors: LhbSector[]
  stocks: LhbStock[]
}

export interface LhbSeat {
  seat_name: string
  seat_type: string
  trader: string | null
  buy_amt: number
  sell_amt: number
  net_amt: number
  reason: string
}

export interface LhbStockDetail {
  date: string | null
  code: string
  name: string
  industry: string
  listings: Array<{
    reason: string
    change_pct: number | null
    net_amt: number
    buy_amt: number
    sell_amt: number
  }>
  buy: LhbSeat[]
  sell: LhbSeat[]
}

/** 盘中盯盘的一条标的判定 */
export interface WatchItem {
  code: string
  stance: '持有' | '减仓' | '观察' | '放弃'
  note: string
}

/** 一轮盘中分析的完整结果 */
export interface WatchDoc {
  at: string
  as_of: string
  snapshot_rows: number
  fresh: boolean
  market: {
    上涨: number
    下跌: number
    涨停: number
    跌停: number
    涨幅中位数: number
    成交额亿: number
    沪深300: number | null
  }
  analysis: {
    source: 'llm' | 'rule'
    mood: string
    summary: string
    items: WatchItem[]
    note?: string
  }
  holdings: Array<Record<string, unknown>>
  candidates: Array<Record<string, unknown>>
  /** 择时状态。老数据里没有这个字段，所以是可选的 */
  regime?: RegimeState | null
}

/**
 * 择时状态：大盘相对均线的位置，以及今天允不允许开新仓。
 * 由后端 `paper.regime_state` 给出，回测与模拟盘共用同一套口径。
 */
export interface RegimeState {
  enabled: boolean
  /** 是否**满额**开新仓。弱势时为 false，但不等于停手——看 weak + scale */
  open_new: boolean
  /** 弱势：大盘在均线下方，进入「只打抱团 + 折仓」模式 */
  weak?: boolean
  /** 弱势时的预算系数：0.5 = 半仓；0 = 该策略在弱市停手 */
  scale?: number
  ma: number
  index_close: number | null
  index_ma: number | null
  gap_pct: number | null
  as_of: string | null
  label: string
  detail: string
}

/** 收盘复盘 */
export interface ReviewDoc {
  at: string
  as_of: string
  text: {
    source: 'llm' | 'rule'
    headline: string
    points: string[]
    tomorrow: string[]
    note?: string
  }
  market: Record<string, number>
  account: Record<string, number>
  /** 持仓逐票：今天买的那只收盘赚了还是亏了、明天怎么操作 */
  holdings?: ReviewHolding[]
  /** 计划 vs 实际：昨天挂的单今天成交了几张、滑点多少、没成交为什么 */
  plan?: ReviewPlanStats | null
}

/** 复盘里的持仓逐票。`day_*` 是今天这一天，`pnl_*` 是这整笔的浮盈 */
export interface ReviewHolding {
  code: string
  name: string
  shares: number
  cost: number
  close: number
  /** 今日盈亏（元）。今日新建仓按买入价算，此前已持有按昨收算 */
  day_pnl: number
  day_pct: number
  /** 整笔浮盈（元 / %） */
  pnl: number
  pnl_pct: number
  stop: number
  /** 收盘价距止损还有多少 %；null 表示没有止损位 */
  dist_stop_pct: number | null
  held_days: number
  today_buy: boolean
  /** 明日动作：继续持有 / 开盘减仓 / 逼近止损 / T+1 不可卖 … */
  action: string
  action_tone: 'flat' | 'warn' | 'brand'
  tone: 'up' | 'down' | 'flat'
  strategy_id?: string
  strategy_name?: string
}

/** 复盘里「计划执行」那一段的统计。只统计，不回写策略参数 */
export interface ReviewPlanStats {
  date: string
  order_count: number
  filled_count: number
  /** 执行率（%）。当天没有挂单时为 null，不是 0 */
  fill_rate: number | null
  /** 平均**不利**滑点（bp）：买单成交价高于委托价、卖单低于委托价为正 */
  avg_adverse_bps: number | null
  kinds: Array<{ kind: string; label: string; orders: number; filled: number }>
  rows: Array<{
    code: string
    name: string
    kind: string
    kind_label: string
    plan_price: number | null
    fill_price: number | null
    shares: number
    adverse_bps: number | null
    status: string
    reason: string
    strategy_id?: string
    strategy_name?: string
  }>
  missed: Array<{
    code: string
    name: string
    kind_label: string
    reason: string
    strategy_name?: string
  }>
  /** 今日了结的交易按退出原因归堆：哪种动作真的在赚钱 */
  by_exit: Array<{
    reason: string
    count: number
    win_rate: number
    pnl: number
    avg_pnl_pct: number
  }>
  by_strategy: Array<{
    strategy_id: string
    strategy_name: string
    orders: number
    filled: number
    fill_rate: number | null
    trades: number
    realized_pnl: number
  }>
}

/** 复盘日记：每个交易日一篇，新的在前 */
export interface ReviewJournal {
  items: ReviewDoc[]
  total: number
  /** 写过日记的最后日期；前端据此判断「今天这篇还没写」 */
  last_as_of: string | null
}

/** 模型接入状态。`last_error` 是「配了 key 但调不通」的唯一线索 */
export interface LlmStatus {
  enabled: boolean
  base_url: string
  model: string
  key_tail: string
  last_error: string | null
  last_error_at: string | null
  last_ok_at: string | null
}

/** 模型连通性自测结果 */
export interface LlmTestResult {
  ok: boolean
  reply: string | null
  status: LlmStatus
  error: string | null
}

/** 实时盯盘状态 */
export interface AutopilotState {
  enabled: boolean
  llm_enabled: boolean
  llm?: LlmStatus
  started_at: string | null
  last_tick: string | null
  last_intraday: string | null
  last_eod_date: string | null
  running: string | null
  watch: WatchDoc | null
  review: ReviewDoc | null
  eod: {
    at: string
    date: string
    steps: Array<Record<string, unknown>>
    evolved?: Array<Record<string, unknown>>
    error?: string
  } | null
  history: Array<{ at: string; mood: string; summary: string; source: string }>
  /** 每日「计划 vs 实际」的对账，留最近 60 天 */
  plan_history?: Array<{
    date: string
    order_count: number
    filled_count: number
    fill_rate: number | null
    avg_adverse_bps: number | null
  }>
  /** 滚成一体的执行质量，进化采纳参数前会读它（一票否决） */
  plan_health?: PlanHealth | null
  error: string | null
}

/** 模拟盘执行质量：成交率与实现滑点，只在有挂单的交易日上统计 */
export interface PlanHealth {
  days: number
  orders: number
  filled: number
  fill_rate: number | null
  avg_adverse_bps: number | null
  from: string | null
  to: string | null
  label: string
  tone: string
}

/** 经验库：《经验》md + 全量平仓统计。统计是用来验证经验里每句话的 */
export interface JournalStats {
  count: number
  win: number
  loss: number
  win_rate: number | null
  avg_win: number | null
  avg_loss: number | null
  expectancy: number | null
  by_reason: Array<{ key: string; count: number; avg: number; win_rate: number }>
  by_held: Array<{ key: string; count: number; avg: number; win_rate: number }>
}

/** 经验库索引：一篇文章一个日期，正文按需取 */
export interface JournalIndex {
  items: Array<{ date: string; title: string; facts: string[] }>
  lessons: string
  stats: JournalStats
  min_edge: number
}

/** 知识库：一篇策略一篇经验 md */
export interface StrategyDocItem {
  id: string
  name: string
  summary: string
}

/** AI 分析：本次喂给模型的材料 */
export interface AiSection {
  id: string
  label: string
  chars: number
}

export interface AiBrief {
  chars: number
  sections: AiSection[]
  /** 实际拼出来的材料原文，界面上可展开核对 */
  text: string
}

export interface AiStatus extends LlmStatus {
  scopes: Array<{ id: string; label: string }>
}

export interface AiTurn {
  role: 'user' | 'assistant'
  content: string
}

/** AI 分析里模型的一次工具调用（只读查询） */
export interface AiToolCall {
  id: string
  name: string
  phase: 'start' | 'done'
  arguments?: string
  ok?: boolean
  summary?: string
  ms?: number
}
