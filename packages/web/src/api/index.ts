import http from './client'
import type {
  AiParse,
  AuthStatus,
  BarsResponse,
  EquityResponse,
  FieldMeta,
  IndexDetail,
  IndexQuote,
  GlobalIndexBook,
  LiveResponse,
  LoginResult,
  MarketOverview,
  MinuteResponse,
  ChipResponse,
  TickResponse,
  OverviewData,
  ProfileResponse,
  SearchHit,
  UserProfile,
  PlanCard,
  PlanSource,
  DismissedPlan,
  PortfolioResponse,
  Quote,
  RiskCheckResult,
  SectorFlow,
  StockProfile,
  SelectResult,
  StrategyPayload,
  Temperature,
  Strategy,
  SysMeta,
  Trade,
  TradeStats,
  WatchGroup,
  DataStatus,
  DataSourceInfo,
  LabBacktest,
  LabEvolveState,
  LabEvoGeneration,
  LabHoldout,
  LabAdoption,
  LabGraduation,
  AutopilotState,
  ReviewJournal,
  JournalIndex,
  JournalStats,
  LlmTestResult,
  WatchDoc,
  LabGenome,
  LabOverview,
  LabPaper,
  LabPlanCard,
  StrategyDocItem,
  HotspotData,
  HotLines,
  LimitUpBoard,
  AnomalyBoard,
  SectorStocks,
  LhbData,
  LhbStockDetail,
  AiBrief,
  AiStatus,
} from '@/types'

export const api = {
  // 登录：状态查询与登录本身是仅有的两个免登录接口
  authStatus: () => http.get<AuthStatus>('/auth/status'),
  login: (username: string, password: string) =>
    http.post<LoginResult>('/auth/login', { username, password }),
  logout: () => http.post<{ logged_out: boolean }>('/auth/logout'),
  changePassword: (old_password: string, new_password: string) =>
    http.post<LoginResult>('/auth/password', { old_password, new_password }),

  overview: () => http.get<OverviewData>('/overview'),

  marketOverview: () => http.get<MarketOverview>('/market/overview'),
  /** 市场热点：板块榜 / 龙头 / 周期相位 / 炒作主线 */
  hotspot: (window = 5, limit = 12) =>
    http.get<HotspotData>('/market/hotspot', { params: { window, limit } }),
  /** 今日炒作主线：原因板块 + 催化 + 3 只龙头。只有一次上游请求，先渲染它 */
  hotlines: (limit = 10) =>
    http.get<HotLines>('/market/hotlines', { params: { limit } }),
  limitUp: (date?: string) =>
    http.get<LimitUpBoard>('/market/limit-up', { params: date ? { date } : {} }),
  /** 短线异动：拉升 / 跌停 / 快速大单 */
  anomaly: (kind: 'all' | 'surge' | 'limit_down' | 'large_buy' = 'all', force = false) =>
    http.get<AnomalyBoard>('/market/anomaly', { params: { kind, force } }),
  /** 板块成分股：行业传板块名，概念传 gn_xxx 代码 */
  sectorStocks: (kind: 'industry' | 'concept', key: string, limit = 40) =>
    http.get<SectorStocks>('/market/sector-stocks', { params: { kind, key, limit } }),
  quotes: (codes?: string[]) =>
    http.get<Quote[]>('/market/quote', { params: codes?.length ? { codes: codes.join(',') } : {} }),
  bars: (params: { code: string; freq?: string; adjust?: string; limit?: number; indicators?: string }) =>
    http.get<BarsResponse>('/market/bars', { params }),
  minute: (code: string) => http.get<MinuteResponse>('/market/minute', { params: { code } }),
  chips: (code: string, days = 250, bins = 120) =>
    http.get<ChipResponse>('/market/chips', { params: { code, days, bins } }),
  ticks: (code: string, limit = 30) =>
    http.get<TickResponse>('/market/ticks', { params: { code, limit } }),
  /** 实时报价：盘中轮询用，服务端 3 秒内合并同批代码的上游请求 */
  marketLive: (codes: string[], indices = true) =>
    http.get<LiveResponse>('/market/live', { params: { codes: codes.join(','), indices } }),
  ranking: (kind: 'gainers' | 'losers' | 'amount', limit = 10) =>
    http.get<Quote[]>('/market/ranking', { params: { kind, limit } }),
  sectorFlow: (limit = 12) => http.get<SectorFlow[]>('/market/sector-flow', { params: { limit } }),
  stockFlow: (code: string) => http.get<Record<string, unknown>>('/market/stock-flow', { params: { code } }),
  /** 龙虎榜：资金净流向 / 流向板块 / 上榜个股 */
  lhb: (date?: string) =>
    http.get<LhbData>('/market/lhb', { params: date ? { date } : {} }),
  /** 单票龙虎榜买卖席位 */
  lhbStock: (code: string, date?: string) =>
    http.get<LhbStockDetail>('/market/lhb/stock', { params: date ? { code, date } : { code } }),
  /** 游资 / 机柜名录 */
  lhbTraders: () =>
    http.get<{ traders: string[]; builtin: Array<{ match: string; trader: string }>; custom: Array<{ match: string; trader: string }> }>(
      '/market/lhb/traders',
    ),
  /** 给席位打游资标签；trader 空串取消自定义标记 */
  lhbMarkTrader: (seat_name: string, trader: string) =>
    http.post<{ seat_name: string; trader: string | null }>('/market/lhb/traders', { seat_name, trader }),
  indices: () => http.get<IndexQuote[]>('/market/indices'),
  globalIndices: () => http.get<GlobalIndexBook>('/market/global-indices'),
  indexDetail: (code: string, days = 120) =>
    http.get<IndexDetail>(`/market/indices/${code}`, { params: { days } }),
  temperature: () => http.get<Temperature>('/market/temperature'),
  search: (q: string, limit = 10) =>
    http.get<SearchHit[]>('/market/search', { params: { q, limit } }),
  /** 公司概况：上市板 / 概念板块 / 主营业务。首次访问要回上游拉 F10，之后读缓存 */
  stockProfile: (code: string, refresh = false) =>
    http.get<StockProfile>(`/market/stock/${code}/profile`, { params: refresh ? { refresh } : {} }),

  watchlist: () => http.get<WatchGroup[]>('/watchlist'),
  addWatch: (code: string, group_id = 'g1') => http.post('/watchlist/items', { code, group_id }),
  removeWatch: (code: string, group_id: string) =>
    http.delete('/watchlist/items', { params: { code, group_id } }),

  portfolio: () => http.get<PortfolioResponse>('/portfolio/summary'),
  equity: (days = 180) => http.get<EquityResponse>('/portfolio/equity', { params: { days } }),
  trades: () => http.get<{ items: Trade[]; stats: TradeStats }>('/portfolio/trades'),

  strategies: () => http.get<Strategy[]>('/select/strategies'),
  fields: () => http.get<FieldMeta[]>('/select/fields'),
  examples: () => http.get<string[]>('/select/examples'),
  parseQuery: (text: string) => http.post<AiParse>('/select/parse', { text }),
  runQuery: (text: string, top_n?: number, only_allowed = true) =>
    http.post<SelectResult>('/select/query', { text, top_n, only_allowed }),
  runSelect: (payload: {
    strategy?: string
    top_n?: number
    exclude_st?: boolean
    /** 只看已开通购买的板块；关掉是纯研究（可以看双创，但不代表能买） */
    only_allowed?: boolean
    spec?: Record<string, unknown>
  }) => http.post<SelectResult>('/select/run', payload),
  createStrategy: (payload: StrategyPayload) => http.post<Strategy>('/select/strategies', payload),
  updateStrategy: (id: string, payload: StrategyPayload) =>
    http.put<Strategy>(`/select/strategies/${id}`, payload),
  deleteStrategy: (id: string) => http.delete<{ deleted: string }>(`/select/strategies/${id}`),

  plans: () =>
    http.get<{ items: PlanCard[]; stats: Record<string, number>; source: PlanSource }>('/signal/plans'),
  planDetail: (id: string) => http.get<{ plan: PlanCard; bars: unknown[] }>(`/signal/plans/${id}`),
  dismissedPlans: () => http.get<{ items: DismissedPlan[]; total: number }>('/signal/plans/dismissed'),
  dismissPlan: (id: string) => http.delete<Record<string, unknown>>(`/signal/plans/${id}`),
  restorePlan: (id: string) =>
    http.post<{ restored: string }>(`/signal/plans/${id}/restore`, null),
  clearDismissedPlans: () =>
    http.delete<{ cleared: number }>('/signal/plans/dismissed'),
  previewPlan: (params: { code: string; strategy?: string; signal_type?: string }) =>
    http.post<PlanCard>('/signal/plans/preview', null, { params }),
  riskCheck: (payload: { code: string; shares: number; price: number }) =>
    http.post<RiskCheckResult>('/signal/risk/check', payload),

  profile: () => http.get<ProfileResponse>('/sys/profile'),
  saveProfile: (patch: Partial<UserProfile>) => http.put<{ profile: UserProfile }>('/sys/profile', patch),

  tasks: () => http.get<Array<Record<string, string>>>('/sys/tasks'),
  meta: () => http.get<SysMeta>('/sys/meta'),
  health: () => http.get<Record<string, unknown>>('/sys/health'),

  // 数据层：库状态、触发同步、数据来源说明
  dataStatus: () => http.get<DataStatus>('/data/status'),
  dataSources: () => http.get<DataSourceInfo>('/data/sources'),
  dataSync: (only = 'all', workers = 24, force = false) =>
    http.post<{ accepted: boolean }>('/data/sync', null, { params: { only, workers, force } }),

  // 策略实验室：回测 / 自进化 / 模拟盘
  labOverview: () => http.get<LabOverview>('/lab/overview'),
  labStrategy: (id: string) => http.get<LabStrategyDetail>(`/lab/strategies/${id}`),
  labBacktest: (payload: {
    strategy: string
    spec?: Record<string, unknown>
    days?: number
    capital?: number
    params?: Record<string, number>
  }) => http.post<LabBacktest>('/lab/backtest', payload),
  labEvolve: (payload: {
    strategy: string
    population?: number
    generations?: number
    days?: number
    max_codes?: number
    apply?: boolean
  }) => http.post<{ accepted: boolean; strategy: string; evaluations: number }>('/lab/evolve', payload),
  labEvolveStatus: () => http.get<LabEvolveState>('/lab/evolve/status'),
  autopilot: () => http.get<AutopilotState>('/lab/autopilot'),
  autopilotToggle: (enabled: boolean) =>
    http.post<AutopilotState>('/lab/autopilot/toggle', { enabled }),
  autopilotRun: (mode: 'intraday' | 'eod' = 'intraday') =>
    http.post<{ accepted: boolean; mode: string; watch?: WatchDoc }>(
      '/lab/autopilot/run', { mode }),
  autopilotHistory: (limit = 30) =>
    http.get<{ items: Array<{ at: string; mood: string; summary: string; source: string }> }>(
      `/lab/autopilot/history?limit=${limit}`),
  /** 复盘日记：每个交易日一篇，新的在前 */
  labReviews: (limit = 30) =>
    http.get<ReviewJournal>(`/lab/reviews?limit=${limit}`),
  llmTest: () => http.post<LlmTestResult>('/lab/llm/test', {}),
  labEvolveApply: (strategy: string) =>
    http.post<{ applied: string; generation: number; score: number }>('/lab/evolve/apply', { strategy }),
  labTick: (payload: { strategy?: string; force?: boolean; capital?: number } = {}) =>
    http.post<{ as_of: string | null; results: Record<string, unknown> }>('/lab/paper/tick', payload),
  labReset: (strategy?: string) =>
    http.post<{ cleared: number }>('/lab/paper/reset', { strategy }),
  /** 删一条自定义策略：后端连带清掉它的账户、回测与进化记录 */
  labDeleteStrategy: (id: string) =>
    http.delete<{ deleted: string }>(`/lab/strategies/${id}`),
  /** 左栏拖拽后的顺序，整份覆盖 */
  labSaveOrder: (order: string[]) =>
    http.put<{ order: string[] }>('/lab/order', { order }),
  /** 知识库：每种策略一篇经验 md + 流程说明 */
  strategyDocs: () => http.get<{ items: StrategyDocItem[] }>('/strategy-docs'),
  strategyDoc: (id: string) =>
    http.get<{ id: string; markdown: string }>(`/strategy-docs/${id}`),
  appendStrategyDoc: (id: string, heading: string, body: string) =>
    http.post<{ id: string; path: string }>(`/strategy-docs/${id}/append`, { heading, body }),
  /** 经验库索引：每日 md 列表 + 滚动《经验》+ 平仓统计 */
  journal: () => http.get<JournalIndex>('/journal'),
  journalDay: (date: string) =>
    http.get<{ date: string; markdown: string }>(`/journal/days/${date}`),
  journalRebuild: (date?: string) =>
    http.post<{ date: string; file: string; stats: Record<string, number | null> }>(
      `/journal/rebuild${date ? `?date=${date}` : ''}`, {}),
  journalLessons: () =>
    http.post<{ markdown: string; stats: JournalStats }>('/journal/lessons', {}),
  labPlans: () =>
    http.get<{
      as_of: string | null
      total: number
      groups: Array<{
        strategy_id: string
        strategy_name: string
        generation: number
        last_run: string | null
        items: LabPlanCard[]
      }>
    }>('/lab/plans'),

  // AI 分析：材料由后端现拼，流式回答见 `@/api/ai`
  aiStatus: () => http.get<AiStatus>('/ai/status'),
  aiBrief: (scopes: string[]) =>
    http.get<AiBrief>('/ai/brief', { params: { scopes: scopes.join(',') } }),
}

/** 单策略详情：账户快照 + 完整回测 + 进化结果 + 毕业判定 */
export interface LabStrategyDetail {
  id: string
  name: string
  spec: Record<string, unknown>
  paper: LabPaper | null
  backtest: LabBacktest | null
  evolution: {
    best: {
      genome: LabGenome
      score: number
      metrics: Record<string, number | null>
      /** 搜索产出的完整策略定义：采纳后原样写进账户，下一次选股就用它 */
      spec?: Record<string, unknown>
    }
    baseline: {
      genome: LabGenome
      score: number
      metrics: Record<string, number | null>
      spec?: Record<string, unknown>
    }
    history: LabEvoGeneration[]
    /** 样本外验证：最后一段没参与搜索的交易日，进化后 vs 原始策略 */
    holdout?: LabHoldout | null
    /** 该不该真把参数换上去：样本外 edge + 连续两次一致 + 风控门槛 */
    adoption?: LabAdoption | null
    notes: string[]
    elapsed: number
    config: Record<string, number | string>
  } | null
  graduation: LabGraduation
}

