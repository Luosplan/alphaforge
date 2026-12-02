export interface NavItem {
  name: string
  to: string
  label: string
  /** 对应 components/AppIcon.vue 的 name */
  icon: string
  /**
   * 底部 tab 用的短名。
   *
   * 侧栏有 180px 宽，写四个字没问题；手机底部均分后每个只有几十 px，
   * 「复盘日记」四个字会被裁掉，窄的地方只能用两个字。
   */
  short?: string
}

export interface NavGroup {
  id: string
  label: string
  items: NavItem[]
}

/**
 * 信息架构（2026-12 重构）：
 *
 * 主路径 4 项：今日 → 持仓 → 策略 → AI 分析
 * 研究 2 项：市场 / 选股；系统项：数据 / 盯盘 / 日记（桌面侧栏二级；手机从工作条或策略进）
 *
 * 已合并：热点、龙虎并进「市场」；知识库并进「策略」；同步独立成「数据」页。
 */
export const NAV_GROUPS: NavGroup[] = [
  {
    id: 'work',
    label: '主路径',
    items: [
      { name: 'overview', to: '/', label: '今日', icon: 'overview' },
      { name: 'portfolio', to: '/portfolio', label: '持仓', icon: 'portfolio' },
      { name: 'lab', to: '/lab', label: '策略', icon: 'lab' },
      { name: 'ai', to: '/ai', label: 'AI 分析', short: 'AI', icon: 'ai' },
    ],
  },
  {
    id: 'research',
    label: '研究',
    items: [
      { name: 'market', to: '/market', label: '市场', icon: 'market' },
      { name: 'screener', to: '/screener', label: '选股', icon: 'screener' },
    ],
  },
  {
    id: 'system',
    label: '系统',
    items: [
      { name: 'data', to: '/data', label: '数据', icon: 'data' },
      { name: 'watch', to: '/watch', label: '盯盘', icon: 'watch' },
      { name: 'journal', to: '/journal', label: '日记', short: '日记', icon: 'journal' },
    ],
  },
]

/** 侧栏扁平列表（兼容旧遍历） */
export const NAV_ITEMS: NavItem[] = NAV_GROUPS.flatMap((g) => g.items)

/** 手机底栏只放主路径 + 市场 + 选股，系统项从顶栏工作条 / 侧栏进 */
export const MOBILE_NAV: NavItem[] = [
  { name: 'overview', to: '/', label: '今日', icon: 'overview' },
  { name: 'portfolio', to: '/portfolio', label: '持仓', icon: 'portfolio' },
  { name: 'lab', to: '/lab', label: '策略', icon: 'lab' },
  { name: 'ai', to: '/ai', label: 'AI 分析', short: 'AI', icon: 'ai' },
  { name: 'market', to: '/market', label: '市场', icon: 'market' },
  { name: 'screener', to: '/screener', label: '选股', icon: 'screener' },
]

/** 市场页内页签：个股 / 涨停 / 异动 / 热点 / 龙虎榜 */
export const MARKET_TABS: Array<{ name: string; to: string; label: string }> = [
  { name: 'market', to: '/market', label: '个股' },
  { name: 'limitUp', to: '/market/limit-up', label: '涨停' },
  { name: 'anomaly', to: '/market/anomaly', label: '异动' },
  { name: 'hotspot', to: '/market/hotspot', label: '热点' },
  { name: 'lhb', to: '/market/lhb', label: '龙虎榜' },
]
