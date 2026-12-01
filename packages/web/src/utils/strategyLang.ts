/**
 * 策略文案：界面上不写 ATR / Z 值 / 基因组这类词。
 * Lab、编辑器、进化对比共用，避免各处各翻一版。
 */

export const FACTOR_LABEL: Record<string, string> = {
  mom5: '近 5 日涨幅',
  mom20: '近一个月涨幅',
  mom60: '近三个月涨幅',
  vol20: '近一个月波动大不大',
  amp5: '近 5 日振幅',
  dist_high: '离一年高点还有多远',
  volratio: '今天量比平时大多少',
  open_pct: '开盘涨了多少（封得早不早）',
  seal_hold: '全天有没有开过板',
  amount: '成交额（是不是中军）',
  mainflow: '主力净流入占比',
  main_net: '主力净流入金额',
  net5d: '近 5 日主力净流入',
  squeeze: '是不是在缩量横盘',
  ma_converge: '均线是否粘在一起',
  pullback5: '离 5 日高点回撤',
  ind_limit_cnt: '同行业今天几只涨停',
  ind_strength: '同行业今天平均涨幅',
  ind_rank_pct: '在同行业里排多前',
  pe: '市盈率',
  roe: '净资产收益率',
  ep: '盈利收益率',
  dividend: '股息率',
  float_mv: '流通市值',
  change_pct: '今日涨跌幅',
  limit_up: '今天涨停',
  limit_cnt: '连板天数',
  above_ma20: '站上 20 日线',
  failed_limit: '摸过涨停但没收住',
}

/** 结构参数：说人话，括号里才是实现口径 */
export const PARAM_LABEL: Record<string, string> = {
  top_n: '最多同时拿几只',
  max_per_industry: '同一行业最多几只',
  stop_atr: '跌破止损就走（按波动定距离）',
  tp1_atr: '赚一截先减一半',
  tp2_atr: '再涨到位清仓',
  time_stop: '拿满几天必须走人',
  market_ma: '大盘均线择时（0=不看）',
  weak_participate: '弱市还做不做',
  weak_huddle: '弱市是否要求板块抱团',
  gap_band: '明天高开多少才买（%）',
  gap_gate: '高开太离谱就放弃',
  need_limit_close: '当天必须封住涨停',
  limit_close_frac: '封板时间占比下限',
  allow_add: '浮盈后还加不加仓',
  leader_escape: '龙头跌停先留命、次日再跑',
  pool_limit_min: '连板下限',
  pool_limit_max: '连板上限',
  sent_min_top: '市场情绪最低连板',
  exclude_st: '排除 ST',
  max_weight: '单票仓位上限',
  trail_give: '浮盈回吐多少就走',
}

export const SPEC_LABEL: Record<string, string> = {
  id: '策略代号',
  name: '策略名称',
  desc: '一句话说明',
  sort: '排序方式',
  ...PARAM_LABEL,
}

export const OP_LABEL: Record<string, string> = {
  '>=': '至少',
  '<=': '至多',
  '>': '大于',
  '<': '小于',
  '=': '等于',
  '!=': '不是',
  is: '为',
  in: '属于',
  between: '介于',
  any: '或',
  all: '且',
}

const EXTRA_FILTER_LABEL: Record<string, string> = {
  limit_up: '今天涨停',
  amount: '成交额（亿）',
  above_ma20: '站上 20 日线',
  above_ma60: '站上 60 日线',
}

export function factorLabel(key: string): string {
  return FACTOR_LABEL[key] ?? EXTRA_FILTER_LABEL[key] ?? key
}

export function paramLabel(key: string): string {
  return PARAM_LABEL[key] ?? SPEC_LABEL[key] ?? key
}

/** 权重 → 口语重视程度（进化产物里常是归一化后的小数） */
export function weightTone(value: number): string {
  const v = value > 1 ? value / 100 : value
  if (v >= 0.28) return '很看重'
  if (v >= 0.16) return '较看重'
  if (v >= 0.08) return '作参考'
  return '轻微参考'
}

/** 编辑器滑杆 0~3 → 轻/中/重 */
export function sliderTone(value: number): string {
  if (value >= 2.5) return '很重'
  if (value >= 1.5) return '偏重'
  if (value >= 0.5) return '一般'
  return '很轻'
}

export function formatSpecValue(key: string, value: unknown): string {
  if (value === null || value === undefined) return '—'
  if (typeof value === 'boolean') {
    if (key === 'weak_participate') return value ? '弱市继续做' : '弱市先停手'
    if (key === 'allow_add') return value ? '允许加仓' : '不加仓'
    if (key === 'leader_escape') return value ? '跌停先留命，次日再跑' : '否'
    if (key === 'gap_gate') return value ? '开' : '关'
    if (key === 'need_limit_close') return value ? '要' : '不要'
    if (key === 'weak_huddle') return value ? '要抱团' : '不要求'
    if (key === 'exclude_st') return value ? '是' : '否'
    return value ? '是' : '否'
  }
  if (Array.isArray(value)) return value.join(' ~ ')
  if (typeof value === 'object') {
    const sort = value as { by?: string; desc?: boolean; label?: string }
    if (sort.by) {
      const name = sort.label || factorLabel(sort.by)
      return `${name}${sort.desc === false ? '（从小到大）' : '（从大到小）'}`
    }
    return JSON.stringify(value)
  }
  if (key === 'market_ma') {
    const n = Number(value)
    return n <= 0 ? '不看大盘' : `沪深300 站上 ${n} 日线才开新仓`
  }
  if (key === 'time_stop') return `${value} 个交易日`
  if (key === 'top_n' || key === 'max_per_industry') return `${value} 只`
  return String(value)
}

export interface FilterLike {
  field?: unknown
  op?: unknown
  value?: unknown
  label?: unknown
}

/** 条件芯片文案：优先用后端 label，否则本地拼 */
export function filterChip(f: FilterLike): string {
  const ready = String(f.label || '').trim()
  if (ready) return ready
  const field = String(f.field || '')
  const join = field === 'any' ? ' 或 ' : field === 'all' ? ' 且 ' : ''
  if (join && Array.isArray(f.value)) {
    return (f.value as FilterLike[]).map(filterChip).join(join)
  }
  const name = factorLabel(field)
  const op = OP_LABEL[String(f.op)] ?? String(f.op || '')
  if (typeof f.value === 'boolean') return f.value ? name : `非${name}`
  if (Array.isArray(f.value)) return `${name} ${f.value[0]}～${f.value[1]}`
  return `${name} ${op} ${f.value ?? ''}`.trim()
}

export function metricLabel(key: string): string {
  const map: Record<string, string> = {
    total_return: '这段时间赚了多少',
    annual_return: '折合年化',
    max_drawdown: '最多亏过多少',
    calmar: '收益 / 回撤比',
    win_rate: '赚钱笔数占比',
    sharpe: '承担风险后的回报',
    sortino: '只看下跌风险的回报',
    volatility: '净值晃动幅度',
    excess_return: '比大盘多赚多少',
    benchmark_return: '同期大盘',
  }
  return map[key] ?? key
}
