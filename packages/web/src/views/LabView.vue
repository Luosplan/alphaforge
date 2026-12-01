<script setup lang="ts">
/**
 * 策略实验室：左栏是策略清单，右栏是选中那一条的全部数据。
 *
 * 为什么拆成两栏：策略从两条变成三条之后，「策略矩阵 + 全策略计划卡 + 详情抽屉」
 * 这套排布把同一条策略的回测、模拟盘、进化摊在了卡片和抽屉两处，对一次账要在
 * 页面上来回搬眼睛。左栏只回答「有哪几条、各自什么水平」，右栏回答「这一条现在
 * 怎么样」，两边不重叠。
 *
 * 左栏顺序可以拖，整份存进 store.json（`PUT /lab/order`）。顺序只是给人看的，
 * 不影响任何计算——盯盘与收盘推进按策略集遍历，不按这个顺序。
 *
 * 一个刻意的取舍：回测不自动跑。装一次回测面板要十几秒（600 只 × 340 天），
 * 而「打开页面」这个动作不值得等这么久。所以首屏只推进模拟盘（那一格很快），
 * 回测交给右栏和左栏底部的按钮，跑完就落盘，下次打开直接读。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowRight, Delete, Edit, TopRight } from '@element-plus/icons-vue'
import { api, type LabStrategyDetail } from '@/api'
import type {
  FieldMeta,
  LabEvolveState,
  LabGenome,
  LabOverview,
  LabPlanCard,
  LabStrategyRow,
  Strategy,
} from '@/types'
import { fmtMoney, fmtPct, toneOf } from '@/utils/format'
import {
  SPEC_LABEL,
  factorLabel,
  filterChip,
  formatSpecValue,
  paramLabel,
  weightTone,
} from '@/utils/strategyLang'
import EquityChart from '@/components/EquityChart.vue'
import PlayBook from '@/components/PlayBook.vue'
import StrategyEditor from '@/components/StrategyEditor.vue'
import KnowledgeView from '@/views/KnowledgeView.vue'

const router = useRouter()
const route = useRoute()

const loading = ref(true)
const overview = ref<LabOverview | null>(null)
const busy = ref('')
const batch = ref({ running: false, done: 0, total: 0, label: '' })

/* 左栏选中项。`''` 是顶上那格「全部策略」，其余是策略 id。 */
const activeId = ref('')
const order = ref<string[]>([])
const dragId = ref('')
const overId = ref('')

const detail = ref<LabStrategyDetail | null>(null)
/* 右栏页签。`board` 只在「全部策略」下存在：选中某条策略之后，
 * 首屏是它的收益概览，计划卡、测试收益、模拟盘、进化各占一页。 */
const rightTab = ref<'board' | 'overview' | 'plans' | 'fills' | 'backtest' | 'paper' | 'evolution' | 'docs'>('board')
const rightTags = computed(() =>
  active.value
    ? ([
        { key: 'overview', label: '概览' },
        { key: 'plans', label: '计划卡' },
        { key: 'fills', label: '成交' },
        { key: 'backtest', label: '测试收益' },
        { key: 'paper', label: '模拟盘' },
        { key: 'evolution', label: '自进化' },
        { key: 'docs', label: '知识库' },
      ] as const)
    : ([
        { key: 'board', label: '策略列表' },
        { key: 'plans', label: '计划卡' },
        { key: 'fills', label: '成交' },
        { key: 'docs', label: '知识库' },
      ] as const),
)

/** 「全部」视角下的合并成交流水；单策略走 detail.paper.trades */
const allFills = ref<Array<{
  id?: string
  code: string
  name: string
  side: string
  trade_date: string
  trade_time?: string
  price: number
  shares: number
  amount: number
  pnl?: number | null
  note?: string
  strategy?: string
}>>([])
const planFilter = ref<'ALL' | 'ENTRY' | 'ADD'>('ALL')

/* 新建 / 编辑自定义策略走全站同一个编辑器（因子权重 · 条件 · 排序），
 * 这里只负责把「当前这条的定义」喂进去，存完跳回它自己。 */
const editorOpen = ref(false)
const editing = ref<Strategy | null>(null)
const fields = ref<FieldMeta[]>([])

const evo = ref<LabEvolveState | null>(null)
/* 回测区间：250 天只能覆盖一种市场状态，牛熊一轮都走不完，
 * 在上头挑参数等于对着一段行情过拟合。默认 5 年——这一段里含两轮下跌
 * （2021-09~2022-12 沪深300 −20%、2022-12~2024-07 −10%）和一轮上涨
 * （+15%），是能同时看到「熊段守不守得住」和「牛段赚不赚得到」的最短窗口。 */
const btDays = ref(1260)
const DAY_OPTIONS = [
  { value: 250, label: '1 年' },
  { value: 750, label: '3 年' },
  { value: 1260, label: '5 年' },
]
const evoForm = ref({ population: 24, generations: 6, days: 500 })
let poller: number | null = null

const strategies = computed<LabStrategyRow[]>(() => overview.value?.strategies ?? [])

function ruleChips(row: LabStrategyRow, limit = 4): string[] {
  const chips = (row.spec.filters || []).map((f) => filterChip(f)).filter(Boolean)
  if (row.spec.pool_limit_min != null || row.spec.pool_limit_max != null) {
    const lo = row.spec.pool_limit_min ?? 1
    const hi = row.spec.pool_limit_max ?? lo
    chips.unshift(lo === hi ? `只做 ${lo} 板` : `只做 ${lo}～${hi} 板`)
  }
  return chips.slice(0, limit)
}

function tradeRules(row: LabStrategyRow | { spec: LabStrategyRow['spec'] } | null): Array<{ k: string; v: string }> {
  if (!row?.spec) return []
  const s = row.spec
  const out: Array<{ k: string; v: string }> = []
  if (s.top_n != null) out.push({ k: '同时最多', v: `${s.top_n} 只` })
  if (s.max_per_industry != null) out.push({ k: '同行上限', v: `${s.max_per_industry} 只` })
  if (s.time_stop != null) out.push({ k: '最长持有', v: `${s.time_stop} 个交易日` })
  if (s.gap_band?.length === 2) out.push({ k: '明天高开', v: `${s.gap_band[0]}%～${s.gap_band[1]}% 才买` })
  if (s.market_ma != null) out.push({ k: '大盘择时', v: formatSpecValue('market_ma', s.market_ma) })
  if (s.weak_participate != null) {
    out.push({ k: '弱市', v: formatSpecValue('weak_participate', s.weak_participate) })
  }
  if (s.allow_add != null) out.push({ k: '加仓', v: formatSpecValue('allow_add', s.allow_add) })
  if (s.leader_escape != null) {
    out.push({ k: '龙头', v: formatSpecValue('leader_escape', s.leader_escape) })
  }
  if (s.stop_atr != null) out.push({ k: '止损', v: '按近波动定距离，跌破就走' })
  if (s.tp1_atr != null) out.push({ k: '止盈', v: '赚一截先减，再涨到位清仓' })
  return out
}

const activeRuleChips = computed(() => (active.value ? ruleChips(active.value, 8) : []))
const activeTradeRules = computed(() => tradeRules(active.value))
const activeWeights = computed(() => {
  const w = active.value?.spec.weights ?? {}
  const rows = Object.entries(w).filter(([, v]) => v > 0)
  const max = Math.max(...rows.map(([, v]) => v), 0.01)
  return rows
    .sort((a, b) => b[1] - a[1])
    .map(([k, v]) => ({
      key: k,
      label: factorLabel(k),
      tone: weightTone(v),
      width: (v / max) * 100,
      value: `${(v * 100).toFixed(0)}%`,
    }))
})

/** 左栏渲染顺序。`order` 是落盘的顺序；表里漏掉的 id（刚新建还没存顺序）
 *  保持后端原顺序挂在末尾，不会被吞掉。 */
const ordered = computed<LabStrategyRow[]>(() => {
  const rank = new Map(order.value.map((id, i) => [id, i]))
  return [...strategies.value].sort(
    (a, b) => (rank.get(a.id) ?? Number.MAX_SAFE_INTEGER) -
      (rank.get(b.id) ?? Number.MAX_SAFE_INTEGER),
  )
})

const active = computed<LabStrategyRow | null>(
  () => strategies.value.find((s) => s.id === activeId.value) ?? null,
)

const allPlans = computed<LabPlanCard[]>(() => overview.value?.plans ?? [])

/** 右栏展示的计划卡：选中某条策略时只看它自己的，选中「全部」时看全部。 */
const plans = computed<LabPlanCard[]>(() => {
  const base = activeId.value
    ? allPlans.value.filter((p) => p.strategy_id === activeId.value)
    : allPlans.value
  if (planFilter.value === 'ALL') return base
  return base.filter((p) => p.signal_type === planFilter.value)
})

/** 计划卡里同一只票可能被多条策略同时选中，这里标出来而不是去重：
 *  「两条策略都选了它」本身就是信息。 */
const planOverlap = computed(() => {
  const count: Record<string, number> = {}
  for (const p of allPlans.value) count[p.code] = (count[p.code] ?? 0) + 1
  return count
})

/** 按策略分组。48 张卡平铺成一张大表读不动，分组之后一眼能看出谁选了谁。 */
interface PlanGroup {
  strategy_id: string
  strategy_name: string
  generation: number
  last_run: string | null
  items: LabPlanCard[]
}

const planGroups = computed<PlanGroup[]>(() => {
  const map = new Map<string, PlanGroup>()
  for (const p of plans.value) {
    let group = map.get(p.strategy_id)
    if (!group) {
      group = {
        strategy_id: p.strategy_id,
        strategy_name: p.strategy_name,
        generation: p.strategy_generation ?? 0,
        last_run: strategies.value.find((s) => s.id === p.strategy_id)?.paper?.last_run ?? null,
        items: [],
      }
      map.set(p.strategy_id, group)
    }
    group.items.push(p)
  }
  return [...map.values()]
})

// ------------------------------------------------------------------ 数据
async function load() {
  const res = await api.labOverview()
  overview.value = res
  order.value = res.strategies.map((s) => s.id)
}

/** 首屏把模拟盘推一格：没跑过就建账户 + 出计划卡，跑过就直接跳过。 */
async function bootstrap() {
  try {
    await api.labTick({})
  } catch {
    /* 推进失败不影响看历史回测 */
  }
  await load()
}

async function refresh() {
  await load()
  if (activeId.value) await loadDetail(activeId.value)
}

async function tick(id?: string, force = false) {
  busy.value = id ? `tick:${id}` : 'tick'
  try {
    const res = await api.labTick({ strategy: id, force })
    const results = Object.values(res.results ?? {}) as Array<Record<string, unknown>>
    const moved = results.filter((r) => r && r.skipped === false).length
    const trades = results.reduce(
      (sum, r) =>
        sum +
        ((r?.steps as Array<{ log?: string[] }> | undefined) ?? []).reduce(
          (n, s) => n + ((s.log as string[] | undefined)?.length ?? 0),
          0,
        ),
      0,
    )
    ElMessage.success(
      id
        ? moved
          ? '模拟盘已推进'
          : '今天已经推进过了'
        : moved
          ? `已推进 ${moved} 个账户 · ${trades} 笔动作`
          : '今天已经推进过了',
    )
    await refresh()
  } finally {
    busy.value = ''
  }
}

async function runBacktest(id: string, quiet = false) {
  busy.value = id
  try {
    await api.labBacktest({ strategy: id, days: btDays.value })
    if (!quiet) ElMessage.success('回测完成')
    await refresh()
  } finally {
    busy.value = ''
  }
}

async function runAllBacktests() {
  const list = strategies.value.filter((s) => s.started || s.builtin)
  batch.value = { running: true, done: 0, total: list.length, label: '' }
  try {
    for (const s of list) {
      batch.value.label = s.name
      await runBacktest(s.id, true)
      batch.value.done += 1
    }
    ElMessage.success(`已回测 ${list.length} 条策略`)
  } finally {
    batch.value = { running: false, done: 0, total: 0, label: '' }
  }
}

async function resetPaper(id?: string) {
  const label = id ? '这条策略的模拟盘账户' : '全部模拟盘账户'
  try {
    await ElMessageBox.confirm(
      `清空${label}：持仓、流水、净值归零，下一天从 100 万起步。回测不受影响。`,
      '清空模拟盘',
      { type: 'warning', confirmButtonText: '清空', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  await api.labReset(id)
  ElMessage.success('已清空')
  await bootstrap()
}

// ------------------------------------------------------------------ 左栏
function onDragStart(id: string, event: DragEvent) {
  dragId.value = id
  overId.value = ''
  event.dataTransfer?.setData('text/plain', id)
  if (event.dataTransfer) event.dataTransfer.effectAllowed = 'move'
}

function onDragOver(id: string) {
  if (dragId.value && dragId.value !== id) overId.value = id
}

function onDragEnd() {
  dragId.value = ''
  overId.value = ''
}

/** 拖到谁身上就插到谁前面。落盘失败时重拉一次，把顺序退回后端的版本 ——
 *  界面上留一个只有本机相信的顺序，比不排序更糟。 */
async function onDrop(targetId: string) {
  const from = dragId.value
  onDragEnd()
  if (!from || from === targetId) return
  const ids = order.value.filter((id) => id !== from)
  const at = ids.indexOf(targetId)
  ids.splice(at < 0 ? ids.length : at, 0, from)
  order.value = ids
  try {
    await api.labSaveOrder(ids)
  } catch {
    await load()
  }
}

function toStrategy(row: LabStrategyRow): Strategy {
  return {
    id: row.id,
    name: row.name,
    desc: row.desc,
    weights: { ...row.spec.weights },
    filters: row.spec.filters as unknown as Strategy['filters'],
    sort: row.spec.sort as unknown as Strategy['sort'],
    top_n: row.spec.top_n,
    max_per_industry: row.spec.max_per_industry,
    exclude_st: row.spec.exclude_st,
    builtin: row.builtin,
  }
}

function openCreate() {
  editing.value = null
  editorOpen.value = true
}

function openEdit(row: LabStrategyRow) {
  editing.value = toStrategy(row)
  editorOpen.value = true
}

async function onSaved(saved: Strategy) {
  await load()
  activeId.value = saved.id
}

async function removeStrategy(row: LabStrategyRow) {
  if (row.builtin) {
    ElMessage.warning('内置策略写在代码里，删不掉；可以「编辑」另存一份副本再改')
    return
  }
  try {
    await ElMessageBox.confirm(
      `删除「${row.name}」：它的模拟盘账户、回测与进化记录会一起清掉，不可恢复。`,
      '删除策略',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  await api.labDeleteStrategy(row.id)
  ElMessage.success('已删除')
  if (activeId.value === row.id) activeId.value = ''
  await load()
}

// ------------------------------------------------------------------ 进化
function startEvolve(id: string) {
  const row = strategies.value.find((s) => s.id === id)
  ElMessageBox.confirm(
    `对「${row?.name ?? id}」遗传搜索：${evoForm.value.population} 个基因组 × ` +
      `${evoForm.value.generations} 代 = ${evoForm.value.population * evoForm.value.generations} 次回测。` +
      '搜完只给结论，不自动覆盖参数。',
    '开始自进化',
    { type: 'info', confirmButtonText: '开始', cancelButtonText: '取消' },
  )
    .then(async () => {
      await api.labEvolve({ strategy: id, ...evoForm.value, apply: false })
      ElMessage.info('已开始，进度在页面上方')
      beginPoll()
      await refresh()
    })
    .catch(() => {})
}

function beginPoll() {
  if (poller) return
  poller = window.setInterval(async () => {
    try {
      evo.value = await api.labEvolveStatus()
      if (!evo.value.running) {
        stopPoll()
        if (evo.value.error) ElMessage.error(`进化失败：${evo.value.error}`)
        else if (evo.value.result) ElMessage.success('进化完成，详情里可以对比与采纳')
        await refresh()
      }
    } catch {
      stopPoll()
    }
  }, 1200)
}

function stopPoll() {
  if (poller) window.clearInterval(poller)
  poller = null
}

async function applyEvolution(id: string) {
  try {
    await ElMessageBox.confirm(
      '采纳后因子权重与结构参数换成搜索结果，下一次选股起生效。已有持仓不动。',
      '采纳进化结果',
      { type: 'warning', confirmButtonText: '采纳', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  const res = await api.labEvolveApply(id)
  ElMessage.success(`已采纳，当前第 ${res.generation} 代`)
  await refresh()
}

// ------------------------------------------------------------------ 详情
/** 右栏的四个页签共用一份 detail。切策略时只换数据，不换页签——
 *  连着看三条策略的测试收益时，每次都被弹回计划卡是纯打扰；
 *  只有从「全部策略」进到某一条时，才落到计划卡。 */
async function loadDetail(id: string) {
  if (!id) {
    detail.value = null
    return
  }
  detail.value = await api.labStrategy(id)
  if (!detail.value.backtest && rightTab.value === 'backtest') rightTab.value = 'plans'
}

watch(activeId, (id) => {
  // 知识库 / 计划卡 / 成交在「全部」与「单策略」都有，切左栏时不要把人踢走
  if (!id) {
    if (!['docs', 'plans', 'fills'].includes(rightTab.value)) rightTab.value = 'board'
  } else if (rightTab.value === 'board') {
    rightTab.value = 'overview'
  }
  loadDetail(id)
})

watch(rightTab, async (tab) => {
  if (tab !== 'fills') return
  if (activeId.value) {
    // 切到成交时强制刷新账户，拿到最新 execution / trades
    await loadDetail(activeId.value)
    return
  }
  try {
    const got = await api.trades()
    allFills.value = got.items
  } catch {
    allFills.value = []
  }
})

const paperTrades = computed(() => {
  const rows = detail.value?.paper?.trades ?? []
  return [...rows].reverse()
})

const executionDays = computed(() => {
  const rows = detail.value?.paper?.execution ?? []
  return [...rows].reverse()
})

// ------------------------------------------------------------------ 展示
function pct(value: number | null | undefined, digits = 2, signed = true): string {
  if (value === null || value === undefined) return '—'
  return fmtPct(value * 100, digits, signed)
}

/** 盈亏一律用「万」并对正数加号：混用元 / 万时一行里的「0」看不出是哪种单位 */
function wan(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—'
  return `${value > 0 ? '+' : ''}${(value / 1e4).toFixed(2)} 万`
}

/** 价格统一两位小数：后端把 17.90 序列化成 17.9，和 17.66 排在一起会参差不齐 */
function px(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—'
  return Number(value).toFixed(2)
}

function openStock(code: string) {
  router.push({ name: 'market', query: { code } })
}

/** 计划卡详情抽屉。整卡点击看细节，跳行情留给右上角那个单独按钮——
 *  以前整卡点击就是跳走，想核对一下止损位也得丢掉当前策略上下文。 */
const planOpen = ref(false)
const planDetail = ref<LabPlanCard | null>(null)

function openPlan(p: LabPlanCard) {
  planDetail.value = p
  planOpen.value = true
}

/** 净值曲线归一到 100，和沪深300 同轴对比；否则一边 100 万一边 100 点没法看 */
const normalizedCurve = computed(() => {
  const eq = detail.value?.backtest?.equity ?? []
  if (eq.length < 2) return { curve: [], bench: [] }
  const base = eq[0].value || 1
  return {
    curve: eq.map((e) => ({ date: e.date, nav: Number(((e.value / base) * 100).toFixed(3)) })),
    bench: eq
      .filter((e) => e.benchmark != null)
      .map((e) => ({ date: e.date, value: e.benchmark as number })),
  }
})

interface GenomeRow {
  key: string
  label: string
  before: number
  after: number
  kind: 'weight' | 'param'
}

const genomeRows = computed<GenomeRow[]>(() => {
  const evoData = detail.value?.evolution
  if (!evoData) return []
  const a = evoData.baseline.genome as LabGenome
  const b = evoData.best.genome as LabGenome
  const rows: GenomeRow[] = Object.keys(b.weights).map((k) => ({
    key: k,
    label: factorLabel(k),
    before: a.weights[k] ?? 0,
    after: b.weights[k] ?? 0,
    kind: 'weight',
  }))
  const structural: Array<keyof LabGenome> = [
    'top_n', 'max_per_industry', 'stop_atr', 'tp1_atr', 'tp2_atr', 'time_stop',
  ]
  for (const key of structural) {
    rows.push({
      key: String(key),
      label: paramLabel(String(key)),
      before: Number(a[key]),
      after: Number(b[key]),
      kind: 'param',
    })
  }
  return rows
})

/* 进化产物 = 完整策略定义；对比表只摊结构参数，这里把选股条件也摊开给人看。 */
const evoSpec = computed<Record<string, unknown> | null>(
  () => (detail.value?.evolution?.best.spec as Record<string, unknown>) ?? null,
)

const specName = computed(() => String(evoSpec.value?.name ?? detail.value?.name ?? ''))
const specDesc = computed(() => String(evoSpec.value?.desc ?? ''))

const specRows = computed(() =>
  Object.entries(evoSpec.value ?? {})
    .filter(([k]) => k !== 'weights' && k !== 'filters' && k !== 'desc' && k !== 'name' && k !== 'id')
    .map(([k, v]) => ({ key: k, label: SPEC_LABEL[k] ?? paramLabel(k), value: formatSpecValue(k, v) })),
)

const specWeights = computed(() => {
  const w = (evoSpec.value?.weights ?? {}) as Record<string, number>
  const rows = Object.entries(w).filter(([, v]) => v > 0)
  const max = Math.max(...rows.map(([, v]) => v), 0.01)
  return rows
    .sort((a, b) => b[1] - a[1])
    .map(([k, v]) => ({
      key: k,
      label: factorLabel(k),
      tone: weightTone(v),
      width: (v / max) * 100,
      value: `${(v * 100).toFixed(0)}%`,
    }))
})

const specFilters = computed(() =>
  ((evoSpec.value?.filters ?? []) as Array<Record<string, unknown>>).map((f, i) => ({
    key: `${f.field}-${i}`,
    text: filterChip(f),
  })),
)

async function copySpec() {
  await navigator.clipboard.writeText(JSON.stringify(evoSpec.value, null, 2))
  ElMessage.success('策略定义已复制到剪贴板')
}

/** 把进化产物追加进知识库对应 md，不再只本地下载。 */
async function exportSpec() {
  const d = detail.value!
  const ev = d.evolution!
  const body = [
    `- 代号：${d.id}　已采纳代次：第 ${d.paper?.generation ?? 0} 代`,
    `- 得分：${ev.best.score}（起点 ${ev.baseline.score}）`,
    `- 搜索：${ev.config.population} 个基因组 × ${ev.config.generations} 代 = ${ev.config.evaluations} 次回测，样本 ${ev.config.days} 个交易日`,
    ev.holdout
      ? `- 样本外：${ev.holdout.start} → ${ev.holdout.end}（${ev.holdout.days} 个交易日）得分差 ${ev.holdout.edge >= 0 ? '+' : ''}${ev.holdout.edge.toFixed(4)}`
      : '',
    '',
    '结构参数',
    '',
    '| 参数 | 值 |',
    '| --- | --- |',
    ...specRows.value.map((r) => `| ${r.label} | ${r.value} |`),
    '',
    '因子权重',
    '',
    '| 因子 | 权重 |',
    '| --- | --- |',
    ...specWeights.value.map((r) => `| ${r.label} | ${r.value} |`),
    '',
    '买票门槛',
    '',
    ...specFilters.value.map((f) => `- ${f.text}`),
    '',
    '说明',
    '',
    ...ev.notes.map((n) => `- ${n}`),
  ].filter((line, i, arr) => !(line === '' && arr[i - 1] === '')).join('\n')
  const got = await api.appendStrategyDoc(d.id, '进化产物', body)
  ElMessage.success(`已写入知识库 ${got.path}`)
}

// 样本外结论分三档。样本外只跑一次，分差 0.05 就是噪声，
// 用一个「保住/没保住」的二元徽标会把平手说成失败。
const holdoutLabel = (level?: string): string => {
  if (level === 'win') return '样本外打赢'
  if (level === 'loss') return '样本外没保住'
  return '样本外打平'
}
const holdoutTone = (level?: string): string => {
  if (level === 'win') return 'brand'
  if (level === 'loss') return 'warn'
  return ''
}

/** 计划卡状态列：以「有没有真的挂委托」为主，停牌/跌破止损才顶上来 */
const planStateLabel = (p: LabPlanCard): string => {
  if (p.live_status === '停牌') return '停牌'
  if (p.live_status === '已跌破止损区') return '已跌破止损区'
  return p.order_state ?? p.live_status ?? p.status_label
}

const planStateTone = (p: LabPlanCard): string => {
  if (p.live_status === '停牌') return 'flat'
  if (p.live_status === '已跌破止损区') return 'down'
  return p.order_tone ?? 'flat'
}

/**
 * 委托价：这张计划卡按什么价执行。
 *
 * 口径跟计划卡一致——`ref_price` 是生成这张卡时的基准价（信号日收盘），
 * 委托就是照着它挂、次日开盘按市价成交，所以它就是「委托价」本身；
 * 不要用 `live_price` 顶替，现价盘中会动，委托价挂了就不动。
 */
const orderPx = (p: LabPlanCard): string | null => px(p.ref_price)

/**
 * 是否真的挂了单：建仓、加仓、减仓三种状态都是真委托。
 *
 * 用**前缀**判「待明日开盘」而不是三个整串相等：后端三种状态共用同一句开头
 * （明天开盘按市价成交），文案以后加一档（比如「待明日开盘止损」）不该让
 * 股数在这一列静默消失。
 */
const orderLive = (p: LabPlanCard): boolean =>
  (p.order_state ?? '').startsWith('待明日开盘')

/**
 * 委托股数只对真挂单有意义。
 *
 * 建仓单的股数是 `sizing.shares`（计划仓位）；**加仓/减仓取 `order_shares`**——
 * 那是本次增量，用 `sizing.shares` 会显示成「减仓 21600 股」，而实际只卖
 * 1/3。择时关闭 / 已持有 / 仅备选没有单子，就不该带股数。
 */
const orderQty = (p: LabPlanCard): string => {
  if (!orderLive(p)) return ''
  const qty = p.order_kind === 'ADD' || p.order_kind === 'TRIM'
    ? p.order_shares
    : p.sizing.shares
  return qty ? ` · ${qty} 股` : ''
}

/**
 * 委托提示。加仓/减仓的股数是**本次增量**，写清楚免得被当成总仓位：
 * 「减仓 5800 股」和「剩余持仓 11600 股」是两件事，用户对账时要分得开。
 */
const orderTitle = (p: LabPlanCard): string => {
  if (p.order_kind === 'ADD') return `加仓 ${p.order_shares ?? 0} 股，次日开盘成交`
  if (p.order_kind === 'TRIM') return `减仓 ${p.order_shares ?? 0} 股，次日开盘成交`
  return '次日开盘市价成交'
}

function applyRouteQuery() {
  const strategy = typeof route.query.strategy === 'string' ? route.query.strategy : ''
  const tab = typeof route.query.tab === 'string' ? route.query.tab : ''
  if (strategy) activeId.value = strategy
  const allowed = activeId.value
    ? ['overview', 'plans', 'fills', 'backtest', 'paper', 'evolution', 'docs']
    : ['board', 'plans', 'fills', 'docs']
  if (allowed.includes(tab)) {
    rightTab.value = tab as typeof rightTab.value
  }
}

onMounted(async () => {
  try {
    fields.value = await api.fields()
  } catch {
    /* 拿不到字段只是不能新建策略，不影响看数据 */
  }
  try {
    await bootstrap()
    evo.value = await api.labEvolveStatus()
    if (evo.value?.running) beginPoll()
    applyRouteQuery()
  } catch {
    ElMessage.error('实验室数据加载失败')
  } finally {
    loading.value = false
  }
})

onBeforeUnmount(stopPoll)
</script>

<template>
  <div v-loading="loading" class="lab">
    <!-- 进化进度：只在跑的时候出现，不占常驻版面 -->
    <section v-if="evo?.running || batch.running" class="panel progress">
      <div class="pg-head">
        <span class="pg-title">
          <template v-if="evo?.running">
            自进化 · {{ evo.name }} · 第 {{ evo.generation }}/{{ evo.of }} 代
          </template>
          <template v-else>批量回测 · {{ batch.label }}</template>
        </span>
        <span class="muted num">
          <template v-if="evo?.running">
            {{ evo.done }}/{{ evo.total }} 次评估 · {{ evo.percent }}%
            <template v-if="evo.eta"> · 预计剩余 {{ evo.eta }}s</template>
          </template>
          <template v-else>{{ batch.done }}/{{ batch.total }}</template>
        </span>
      </div>
      <el-progress
        :percentage="evo?.running ? Math.min(evo.percent, 100) : (batch.done / Math.max(batch.total, 1)) * 100"
        :show-text="false"
        :stroke-width="5"
      />
      <div v-if="evo?.running && evo.best" class="pg-best num">
        当前最优 · 收益/回撤 {{ evo.best.calmar ?? '—' }} · 胜率 {{ evo.best.win_rate ?? '—' }}% ·
        回撤 {{ pct(evo.best.max_drawdown) }}
      </div>
    </section>

    <div class="split">
      <!-- ------------------------------------------------ 左栏：策略清单 -->
      <aside class="panel side">
        <header class="side-head">
          <div class="panel-title">策略</div>
          <span class="muted num">{{ strategies.length }} 条</span>
        </header>

        <ul class="slist">
          <li class="sitem sall" :class="{ active: !activeId }" @click="activeId = ''">
            <div class="si-body">
              <div class="si-top">
                <span class="si-name">全部策略</span>
              </div>
              <div class="si-meta num">
                <span class="muted">{{ allPlans.length }} 张计划卡</span>
              </div>
            </div>
          </li>

          <li
            v-for="s in ordered"
            :key="s.id"
            class="sitem"
            :class="{
              active: s.id === activeId,
              dragging: s.id === dragId,
              'drop-before': s.id === overId,
            }"
            draggable="true"
            @click="activeId = s.id"
            @dragstart="onDragStart(s.id, $event)"
            @dragover.prevent="onDragOver(s.id)"
            @drop.prevent="onDrop(s.id)"
            @dragend="onDragEnd"
          >
            <span class="si-grab" title="拖动排序">⋮⋮</span>
            <div class="si-body">
              <div class="si-top">
                <span class="si-name">{{ s.name }}</span>
                <span v-if="s.graduation?.ready" class="chip brand">可实盘</span>
                <span v-else-if="s.generation" class="chip brand">{{ s.generation }} 代</span>
              </div>
              <div class="si-meta num">
                <span :class="toneOf(s.backtest?.metrics.total_return)">
                  {{ s.backtest ? pct(s.backtest.metrics.total_return) : '未回测' }}
                </span>
                <template v-if="s.paper">
                  <span class="dot">·</span>
                  <span :class="toneOf(s.paper.summary.pnl)">
                    {{ fmtPct(s.paper.summary.pnl_pct) }}
                  </span>
                  <span class="dot">·</span>
                  <span class="muted">{{ s.paper.plans }} 张</span>
                </template>
                <template v-else>
                  <span class="dot">·</span>
                  <span class="muted">模拟盘未启动</span>
                </template>
              </div>
            </div>
            <div class="si-ops" @click.stop>
              <el-tooltip content="编辑" placement="top" :show-after="150">
                <button class="si-op" type="button" @click="openEdit(s)">
                  <el-icon><Edit /></el-icon>
                </button>
              </el-tooltip>
              <el-tooltip
                v-if="!s.builtin"
                content="删除"
                placement="top"
                :show-after="150"
              >
                <button class="si-op danger" type="button" @click="removeStrategy(s)">
                  <el-icon><Delete /></el-icon>
                </button>
              </el-tooltip>
            </div>
          </li>
        </ul>

        <footer class="side-foot">
          <el-button class="side-add" plain @click="openCreate">+ 添加策略</el-button>
        </footer>
      </aside>

      <!-- ------------------------------------------------ 右栏 -->
      <!-- 一块面板 + 页签：计划卡 / 测试收益 / 模拟盘 / 自进化。
           以前计划卡是一张独立卡片，回测、模拟盘、进化挤在下面另一个页签组里，
           同一批数字散在两处，对账要在页面上来回搬眼睛。 -->
      <section class="main">
        <section class="panel lab-main">
          <div v-if="active" class="panel-head wrap">
            <div class="panel-title">
              {{ active.name }}
              <span v-if="active.generation" class="chip brand">
                已进化 {{ active.generation }} 代
              </span>
              <span v-if="active.paper?.is_stale" class="chip warn">待推进</span>
            </div>

            <div class="head-tools">
              <el-button size="small" :loading="busy === active.id" @click="runBacktest(active.id)">
                回测
              </el-button>
              <el-button size="small" :disabled="!!evo?.running" @click="startEvolve(active.id)">
                进化
              </el-button>
              <el-button size="small" @click="openEdit(active)">编辑</el-button>
              <el-button v-if="!active.builtin" size="small" @click="removeStrategy(active)">
                删除
              </el-button>
              <el-button size="small" text @click="resetPaper(active.id)">清空模拟盘</el-button>
            </div>
          </div>

          <div class="panel-body">
            <div class="tag-bar">
              <div class="tag-btns">
                <el-tag
                  v-for="t in rightTags"
                  :key="t.key"
                  :type="rightTab === t.key ? 'primary' : 'info'"
                  :effect="rightTab === t.key ? 'dark' : 'plain'"
                  class="tag-btn"
                  @click="rightTab = t.key"
                >
                  {{ t.label }}
                </el-tag>
              </div>
              <div v-if="active" class="run-cfg">
                <span class="rc-k">回测区间</span>
                <el-select v-model="btDays" size="small" style="width: 76px">
                  <el-option
                    v-for="o in DAY_OPTIONS"
                    :key="o.value"
                    :value="o.value"
                    :label="o.label"
                  />
                </el-select>
                <span class="rc-sep" />
                <span class="rc-k">进化</span>
                <el-select v-model="evoForm.population" size="small" style="width: 66px">
                  <el-option :value="12" label="12" />
                  <el-option :value="24" label="24" />
                  <el-option :value="36" label="36" />
                </el-select>
                <span class="rc-x">×</span>
                <el-select v-model="evoForm.generations" size="small" style="width: 58px">
                  <el-option :value="3" label="3" />
                  <el-option :value="6" label="6" />
                  <el-option :value="12" label="12" />
                </el-select>
                <span class="rc-k">代</span>
              </div>
            </div>
            <div class="tag-content">
              <template v-if="active">
                <div v-if="rightTab === 'overview'" class="overview-pane">
                  <div class="dt-strip mh-strip">
                    <div>
                      <span class="k">这段赚了多少</span>
                      <b class="num" :class="toneOf(active.backtest?.metrics.total_return)">
                        {{ active.backtest ? pct(active.backtest.metrics.total_return) : '—' }}
                      </b>
                    </div>
                    <div>
                      <span class="k">折合年化</span>
                      <b class="num" :class="toneOf(active.backtest?.metrics.annual_return)">
                        {{ active.backtest ? pct(active.backtest.metrics.annual_return) : '—' }}
                      </b>
                    </div>
                    <div>
                      <span class="k">最多亏过</span>
                      <b class="num down">
                        {{ active.backtest ? pct(active.backtest.metrics.max_drawdown) : '—' }}
                      </b>
                    </div>
                    <div>
                      <span class="k">收益/回撤比</span>
                      <b class="num" :class="toneOf(active.backtest?.metrics.calmar)">
                        {{ active.backtest ? active.backtest.metrics.calmar : '—' }}
                      </b>
                    </div>
                    <div>
                      <span class="k">赚钱笔数占比</span>
                      <b class="num">
                        {{ active.backtest ? `${active.backtest.metrics.win_rate}%` : '—' }}
                      </b>
                    </div>
                    <div>
                      <span class="k">模拟盘净值</span>
                      <b class="num">{{ active.paper ? fmtMoney(active.paper.summary.nav) : '未启动' }}</b>
                    </div>
                    <div>
                      <span class="k">模拟累计盈亏</span>
                      <b class="num" :class="toneOf(active.paper?.summary.pnl)">
                        {{ active.paper ? wan(active.paper.summary.pnl) : '—' }}
                      </b>
                    </div>
                  </div>

                  <section class="rule-block">
                    <div class="block-title">
                      买什么样的票
                      <span class="muted">下面每条都要满足</span>
                    </div>
                    <div v-if="activeRuleChips.length" class="rule-chips">
                      <span v-for="(c, i) in activeRuleChips" :key="i" class="rule-chip">{{ c }}</span>
                    </div>
                    <p v-else class="muted sm">没有硬门槛，主要靠「更看重什么」排序。</p>
                  </section>

                  <section v-if="activeWeights.length" class="rule-block">
                    <div class="block-title">更看重什么</div>
                    <div class="wg">
                      <div v-for="w in activeWeights" :key="w.key" class="wg-row">
                        <span class="wg-label">{{ w.label }}</span>
                        <span class="wg-bar"><i :style="{ width: `${w.width}%` }" /></span>
                        <span class="wg-tone">{{ w.tone }}</span>
                        <span class="num">{{ w.value }}</span>
                      </div>
                    </div>
                  </section>

                  <section v-if="activeTradeRules.length" class="rule-block">
                    <div class="block-title">怎么买卖</div>
                    <div class="trade-rules">
                      <div v-for="r in activeTradeRules" :key="r.k" class="tr-row">
                        <span class="k">{{ r.k }}</span>
                        <span class="v">{{ r.v }}</span>
                      </div>
                    </div>
                  </section>

                  <p class="ov-note">
                    上面收益数字来自历史回测；模拟盘净值是纸面账户，推进后才跟着变钱。两者不混算。
                  </p>
                </div>
              </template>

              <template v-if="!active">
                <div v-if="rightTab === 'board'">
                  <div class="scards">
                  <article
                    v-for="s in ordered"
                    :key="s.id"
                    class="scard"
                    @click="activeId = s.id"
                  >
                    <header class="scard-head">
                      <div class="scard-title">
                        <span class="scard-name">{{ s.name }}</span>
                        <span v-if="s.generation" class="chip brand">{{ s.generation }} 代</span>
                        <span v-if="s.paper?.is_stale" class="chip warn">待推进</span>
                      </div>
                      <el-button
                        class="scard-open"
                        size="small"
                        text
                        @click.stop="activeId = s.id"
                      >
                        详情
                        <el-icon class="scard-open-ic"><ArrowRight /></el-icon>
                      </el-button>
                    </header>
                    <p class="scard-desc">{{ s.desc || '用户自定义策略' }}</p>
                    <div v-if="ruleChips(s).length" class="scard-rules">
                      <span v-for="(c, i) in ruleChips(s)" :key="i" class="rule-chip">{{ c }}</span>
                    </div>
                    <div class="scard-metrics">
                      <div>
                        <span class="k">这段收益</span>
                        <b class="num" :class="toneOf(s.backtest?.metrics.total_return)">
                          {{ s.backtest ? pct(s.backtest.metrics.total_return) : '—' }}
                        </b>
                      </div>
                      <div>
                        <span class="k">最多亏过</span>
                        <b class="num down">
                          {{ s.backtest ? pct(s.backtest.metrics.max_drawdown) : '—' }}
                        </b>
                      </div>
                      <div>
                        <span class="k">赚钱占比</span>
                        <b class="num">
                          {{ s.backtest ? `${s.backtest.metrics.win_rate}%` : '—' }}
                        </b>
                      </div>
                      <div>
                        <span class="k">模拟盈亏</span>
                        <b class="num" :class="toneOf(s.paper?.summary.pnl)">
                          {{ s.paper ? wan(s.paper.summary.pnl) : '未启动' }}
                        </b>
                      </div>
                      <div>
                        <span class="k">模拟胜率</span>
                        <b class="num">
                          {{ s.paper ? `${s.paper.statistics.win_rate}%` : '—' }}
                        </b>
                      </div>
                      <div>
                        <span class="k">推进到</span>
                        <b class="num">{{ s.paper?.last_run ?? '—' }}</b>
                      </div>
                    </div>
                    <footer class="scard-ops" @click.stop>
                      <el-button
                        size="small"
                        text
                        :loading="busy === s.id"
                        @click="runBacktest(s.id)"
                      >
                        回测
                      </el-button>
                      <el-button
                        size="small"
                        text
                        :loading="busy === `tick:${s.id}`"
                        @click="tick(s.id)"
                      >
                        {{ s.paper ? '推进模拟盘' : '启动模拟盘' }}
                      </el-button>
                      <el-button size="small" text @click="resetPaper(s.id)">
                        清空模拟盘
                      </el-button>
                    </footer>
                  </article>
                  </div>
                </div>
              </template>

              <div v-if="rightTab === 'plans'">
                <div class="plans-bar">
                  <span>
                    今日计划卡 · {{ active ? active.name : '全策略' }}
                  </span>
                  <el-radio-group v-model="planFilter" size="small">
                    <el-radio-button value="ALL">全部</el-radio-button>
                    <el-radio-button value="ENTRY">建仓单</el-radio-button>
                    <el-radio-button value="ADD">加仓单</el-radio-button>
                  </el-radio-group>
                </div>
                <div v-if="planGroups.length" class="plans-scroll">
                  <section v-for="g in planGroups" :key="g.strategy_id" class="pgroup">
                    <header class="pg-row">
                      <span class="pg-name">{{ g.strategy_name }}</span>
                      <span class="chip">{{ g.items.length }} 张</span>
                      <span v-if="g.generation" class="chip brand">第 {{ g.generation }} 代参数</span>
                      <span v-if="g.last_run" class="muted num pg-run">
                        基于 {{ g.last_run }} 收盘生成
                      </span>
                    </header>
                    <div class="pcards">
                      <article
                        v-for="p in g.items"
                        :key="p.plan_id"
                        class="pcard"
                        @click="openPlan(p)"
                      >
                        <header class="pcard-head">
                          <div class="pcard-stock">
                            <span class="pcard-name">{{ p.name }}</span>
                            <span class="pcard-code num">{{ p.code }}</span>
                          </div>
                          <div class="pcard-tags">
                            <span
                              class="pill"
                              :class="p.signal_type === 'ADD' ? 'holding' : 'triggered'"
                            >
                              {{ p.signal_label }}
                            </span>
                            <span v-if="(planOverlap[p.code] ?? 0) > 1" class="chip brand x2">
                              {{ planOverlap[p.code] }} 策略共选
                            </span>
                            <button
                              type="button"
                              class="pcard-jump"
                              :title="`打开 ${p.name} 的行情`"
                              @click.stop="openStock(p.code)"
                            >
                              <el-icon><TopRight /></el-icon>
                            </button>
                          </div>
                        </header>
                        <div class="pcard-meta muted">
                          <span>{{ p.industry || '—' }}</span>
                          <span class="dot">·</span>
                          <span class="num">
                            {{ p.live_price ? '现价' : '参考价' }} {{ px(p.live_price ?? p.ref_price) }}
                          </span>
                          <span class="dot">·</span>
                          <span class="num">置信 {{ p.confidence }}</span>
                        </div>
                        <div class="pcard-metrics">
                          <div>
                            <span class="k">买点</span>
                            <b
                              class="num"
                              :title="
                                p.entry_rule
                                  ? `次日开盘落在 ${p.entry_rule} 才建仓；止损距离按近期波动定`
                                  : '建仓区由 ATR(14) 定标尺'
                              "
                            >
                              <template v-if="p.entry_rule">{{ p.entry_rule }}</template>
                              <template v-else>
                                {{ px(p.zones.entry.low) }} – {{ px(p.zones.entry.high) }}
                              </template>
                            </b>
                          </div>
                          <div>
                            <span class="k">止损</span>
                            <b class="num down">{{ px(p.zones.stop.high) }}</b>
                          </div>
                          <div>
                            <span class="k">距止损</span>
                            <b class="num down">
                              {{ p.stop_distance_pct == null ? '—' : fmtPct(p.stop_distance_pct) }}
                            </b>
                          </div>
                          <div>
                            <span class="k">TP1 / TP2</span>
                            <b class="num">
                              <span class="up">{{ px(p.zones.target[0]?.high) }}</span>
                              <template v-if="p.zones.target[1]">
                                <span class="muted"> / </span>
                                <span class="up">{{ px(p.zones.target[1].high) }}</span>
                              </template>
                            </b>
                          </div>
                        </div>
                        <div
                          class="pcard-order"
                          :title="orderLive(p) ? orderTitle(p) : '未挂单，价格为计划价'"
                        >
                          <span class="p-status" :class="planStateTone(p)">
                            {{ planStateLabel(p) }}
                          </span>
                          <span class="p-order num" :class="{ muted: !orderLive(p) }">
                            {{ orderPx(p) }}{{ orderQty(p) }}
                          </span>
                        </div>
                        <div v-if="p.playbook?.length" class="pcard-script">
                          <span class="pcard-script-title">明日操作</span>
                          <PlayBook :steps="p.playbook" :limit="3" />
                        </div>
                        <p v-if="p.llm?.reason" class="p-llm" :title="p.llm.reason">
                          模型：{{ p.llm.reason }}
                        </p>
                        <footer class="pcard-foot">
                          <el-button size="small" text type="primary" @click.stop="openPlan(p)">
                            计划详情
                          </el-button>
                        </footer>
                      </article>
                    </div>
                  </section>
                </div>
                <div v-else class="empty">暂无计划卡</div>
                <div v-if="plans.length" class="p-legend">
                  <span class="pl-note">
                    共 {{ plans.length }} 张 · {{ planGroups.length }} 条策略
                  </span>
                </div>
              </div>

              <div v-if="rightTab === 'fills'" class="dt-body fills-pane">
                <template v-if="active">
                  <template v-if="detail && detail.id === active.id">
                    <template v-if="detail.paper">
                      <div class="dt-strip">
                        <div>
                          <span class="k">成交笔数</span>
                          <b class="num">{{ detail.paper.statistics.trade_count }}</b>
                        </div>
                        <div>
                          <span class="k">已了结</span>
                          <b class="num">{{ detail.paper.statistics.closed_count }}</b>
                        </div>
                        <div>
                          <span class="k">胜率</span>
                          <b class="num">{{ detail.paper.statistics.win_rate }}%</b>
                        </div>
                        <div>
                          <span class="k">已实现盈亏</span>
                          <b class="num" :class="toneOf(detail.paper.statistics.realized_pnl)">
                            {{ fmtMoney(detail.paper.statistics.realized_pnl) }}
                          </b>
                        </div>
                      </div>

                      <section v-if="executionDays.length" class="fill-block">
                        <div class="block-title">
                          计划卡撮合
                          <span class="muted">挂单次日开盘对照：成了还是被 gap / 一字板挡掉</span>
                        </div>
                        <div v-for="day in executionDays" :key="day.date" class="exec-day">
                          <div class="exec-head">
                            <b class="num">{{ day.date }}</b>
                            <span class="muted">
                              成交 {{ day.filled_count }}/{{ day.order_count }}
                              <template v-if="day.fill_rate != null"> · {{ day.fill_rate }}%</template>
                              <template v-if="day.avg_adverse_bps != null">
                                · 滑点 {{ day.avg_adverse_bps }}bp
                              </template>
                            </span>
                          </div>
                          <table v-if="day.rows?.length" class="dtable">
                            <thead>
                              <tr>
                                <th>标的</th>
                                <th>动作</th>
                                <th>状态</th>
                                <th class="ta-r">计划价</th>
                                <th class="ta-r">成交价</th>
                                <th class="ta-r">股数</th>
                                <th>说明</th>
                              </tr>
                            </thead>
                            <tbody>
                              <tr v-for="(r, i) in day.rows" :key="`${day.date}-${r.code}-${i}`">
                                <td>
                                  <button class="linkish" type="button" @click="openStock(r.code)">
                                    {{ r.name }}
                                    <span class="num muted"> {{ r.code }}</span>
                                  </button>
                                </td>
                                <td>{{ r.kind_label }}</td>
                                <td>
                                  <span class="pill" :class="r.status === '成交' ? 'triggered' : 'holding'">
                                    {{ r.status }}
                                  </span>
                                </td>
                                <td class="ta-r num">{{ r.plan_price ?? '—' }}</td>
                                <td class="ta-r num">{{ r.fill_price ?? '—' }}</td>
                                <td class="ta-r num">{{ r.shares || '—' }}</td>
                                <td class="muted">
                                  {{ r.reason || (r.adverse_bps != null ? `滑点 ${r.adverse_bps}bp` : '') }}
                                </td>
                              </tr>
                            </tbody>
                          </table>
                          <div v-if="day.skips?.length" class="skip-list">
                            <div v-for="(s, i) in day.skips" :key="i" class="muted">
                              {{ s.code }} · {{ s.bucket || '跳过' }} · {{ s.reason }}
                            </div>
                          </div>
                        </div>
                      </section>

                      <section class="fill-block">
                        <div class="block-title">
                          成交流水
                          <span class="muted">模拟盘买卖记账</span>
                        </div>
                        <table v-if="paperTrades.length" class="dtable">
                          <thead>
                            <tr>
                              <th class="ta-r">日期</th>
                              <th>标的</th>
                              <th>方向</th>
                              <th class="ta-r">价格</th>
                              <th class="ta-r">股数</th>
                              <th class="ta-r">盈亏</th>
                              <th>原因</th>
                            </tr>
                          </thead>
                          <tbody>
                            <tr v-for="t in paperTrades" :key="t.id">
                              <td class="ta-r num">{{ t.date.slice(5) }}</td>
                              <td>
                                <button class="linkish" type="button" @click="openStock(t.code)">
                                  {{ t.name }}
                                  <span class="num muted"> {{ t.code }}</span>
                                </button>
                              </td>
                              <td>
                                <span class="pill" :class="t.side === 'BUY' ? 'triggered' : 'holding'">
                                  {{ t.side === 'BUY' ? '买入' : '卖出' }}
                                </span>
                              </td>
                              <td class="ta-r num">{{ t.price }}</td>
                              <td class="ta-r num">{{ t.shares }}</td>
                              <td class="ta-r num" :class="t.pnl == null ? '' : toneOf(t.pnl)">
                                {{ t.pnl == null ? '—' : fmtMoney(t.pnl) }}
                              </td>
                              <td class="muted">{{ t.reason }}</td>
                            </tr>
                          </tbody>
                        </table>
                        <div v-else class="empty sm">还没有成交。推进模拟盘后，计划卡撮合结果会出现在这里。</div>
                      </section>
                    </template>
                    <div v-else class="empty sm">尚未启动模拟盘。先推进一次，再看计划卡撮合与成交流水。</div>
                  </template>
                  <div v-else class="empty">正在加载…</div>
                </template>

                <template v-else>
                  <div class="block-title">
                    全策略成交流水
                    <span class="muted">点左侧某条策略可看计划卡撮合对照</span>
                  </div>
                  <table v-if="allFills.length" class="dtable">
                    <thead>
                      <tr>
                        <th class="ta-r">日期</th>
                        <th>标的</th>
                        <th>方向</th>
                        <th class="ta-r">价格</th>
                        <th class="ta-r">股数</th>
                        <th class="ta-r">盈亏</th>
                        <th>策略</th>
                        <th>备注</th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr v-for="(t, i) in allFills" :key="t.id || i">
                        <td class="ta-r num">{{ t.trade_date.slice(5) }}</td>
                        <td>
                          <button class="linkish" type="button" @click="openStock(t.code)">
                            {{ t.name }}
                            <span class="num muted"> {{ t.code }}</span>
                          </button>
                        </td>
                        <td>
                          <span class="pill" :class="t.side === 'BUY' ? 'triggered' : 'holding'">
                            {{ t.side === 'BUY' ? '买入' : '卖出' }}
                          </span>
                        </td>
                        <td class="ta-r num">{{ t.price }}</td>
                        <td class="ta-r num">{{ t.shares }}</td>
                        <td class="ta-r num" :class="t.pnl == null ? '' : toneOf(t.pnl)">
                          {{ t.pnl == null ? '—' : fmtMoney(t.pnl) }}
                        </td>
                        <td>{{ t.strategy || '—' }}</td>
                        <td class="muted">{{ t.note || '' }}</td>
                      </tr>
                    </tbody>
                  </table>
                  <div v-else class="empty sm">还没有成交记录</div>
                </template>
              </div>

              <template v-if="active">
                <div v-if="rightTab === 'backtest'">
                  <template v-if="detail && detail.id === active?.id">
                  <div v-if="detail.backtest?.available" class="dt-body">

                    <div class="block-title">
                      净值曲线（归一 100）
                      <span class="muted">
                        {{ detail.backtest.period.start }} → {{ detail.backtest.period.end }} ·
                        {{ detail.backtest.period.days }} 个交易日
                      </span>
                    </div>
                    <EquityChart :curve="normalizedCurve.curve" :benchmark="normalizedCurve.bench" :height="248" />

                    <div class="block-title">分项指标</div>
                    <div class="mgrid">
                      <div><span>胜率</span><b class="num">{{ detail.backtest.metrics.win_rate }}%</b></div>
                      <div>
                        <span>盈亏笔数</span>
                        <b class="num">
                          {{ detail.backtest.metrics.win_count }} / {{ detail.backtest.metrics.loss_count }}
                        </b>
                      </div>
                      <div>
                        <span>盈亏比</span>
                        <b class="num">{{ detail.backtest.metrics.profit_factor }}</b>
                      </div>
                      <div>
                        <span>平均持仓</span>
                        <b class="num">{{ detail.backtest.metrics.avg_hold_days }} 日</b>
                      </div>
                      <div>
                        <span>年换手</span>
                        <b class="num">{{ detail.backtest.metrics.turnover }} 倍</b>
                        <!-- 仓位和换手放一格：它们是一对，单看换手高会以为是调仓勤，
                             实际可能是「钱没买满 + 反复补仓」 -->
                        <i class="dt-sub num">
                          平均仓位 {{ Math.round((detail.backtest.metrics.avg_exposure ?? 0) * 100) }}%
                        </i>
                      </div>
                      <div>
                        <span>夏普 / 索提诺</span>
                        <b class="num">
                          {{ detail.backtest.metrics.sharpe }} / {{ detail.backtest.metrics.sortino }}
                        </b>
                        <i class="dt-sub num">
                          波动率 {{ pct(detail.backtest.metrics.volatility, 2, false) }}
                        </i>
                      </div>
                      <div>
                        <span>基准收益</span>
                        <b class="num">{{ pct(detail.backtest.metrics.benchmark_return) }}</b>
                      </div>
                      <div>
                        <span>超额收益</span>
                        <b class="num" :class="toneOf(detail.backtest.metrics.excess_return)">
                          {{ pct(detail.backtest.metrics.excess_return) }}
                        </b>
                      </div>
                    </div>

                    <div class="block-title">生效权重</div>
                    <div class="wg">
                      <div v-for="(w, k) in detail.backtest.weights" :key="k" class="wg-row">
                        <span class="wg-label">{{ factorLabel(k) }}</span>
                        <span class="wg-bar"><i :style="{ width: `${Math.max(w * 100, 2)}%` }" /></span>
                        <span class="num">{{ (w * 100).toFixed(1) }}%</span>
                      </div>
                      <div v-if="!Object.keys(detail.backtest.weights).length" class="muted">
                        这条策略没有可回测的权重（全部依赖估值字段）
                      </div>
                    </div>

                    <template v-if="detail.backtest.dropped.length">
                      <div class="block-title">回测中摘掉的权重</div>
                      <div class="drops">
                        <div v-for="d in detail.backtest.dropped" :key="d.key" class="drop">
                          <b>{{ d.label }}</b>
                          <span class="num">{{ (d.weight * 100).toFixed(0) }}%</span>
                          <span class="drop-why">{{ d.reason }}</span>
                        </div>
                      </div>
                    </template>

                    <div class="block-title">
                      期末持仓
                      <span class="muted">{{ detail.backtest.positions.length }} 只</span>
                    </div>
                    <table class="dtable">
                      <thead>
                        <tr>
                          <th>标的</th>
                          <th class="ta-r">股数</th>
                          <th class="ta-r">成本</th>
                          <th class="ta-r">现价</th>
                          <th class="ta-r">浮动盈亏</th>
                          <th class="ta-r">止损 / 一档止盈</th>
                          <th class="ta-r">持有</th>
                        </tr>
                      </thead>
                      <tbody>
                        <tr v-for="h in detail.backtest.positions" :key="h.code">
                          <td>
                            {{ h.name }}<span class="num muted"> {{ h.code }}</span>
                          </td>
                          <td class="ta-r num">{{ h.shares }}</td>
                          <td class="ta-r num">{{ h.cost }}</td>
                          <td class="ta-r num">{{ h.price }}</td>
                          <td class="ta-r num" :class="toneOf(h.pnl)">
                            {{ fmtMoney(h.pnl) }} / {{ fmtPct(h.pnl_pct) }}
                          </td>
                          <td class="ta-r num muted">{{ h.stop }} / {{ h.tp1 }}</td>
                          <td class="ta-r num">{{ h.hold_days }} 日</td>
                        </tr>
                      </tbody>
                    </table>

                    <div class="block-title">
                      成交流水
                      <span class="muted">最近 {{ detail.backtest.trades.length }} 笔</span>
                    </div>
                    <table class="dtable">
                      <thead>
                        <tr>
                          <th class="ta-r">日期</th>
                          <th>标的</th>
                          <th>方向</th>
                          <th class="ta-r">价格</th>
                          <th class="ta-r">股数</th>
                          <th class="ta-r">盈亏</th>
                          <th>原因</th>
                        </tr>
                      </thead>
                      <tbody>
                        <tr v-for="t in [...detail.backtest.trades].reverse()" :key="t.id">
                          <td class="ta-r num">{{ t.date.slice(5) }}</td>
                          <td>{{ t.name }}<span class="num muted"> {{ t.code }}</span></td>
                          <td>
                            <span class="pill" :class="t.side === 'BUY' ? 'triggered' : 'holding'">
                              {{ t.side === 'BUY' ? '买入' : '卖出' }}
                            </span>
                          </td>
                          <td class="ta-r num">{{ t.price }}</td>
                          <td class="ta-r num">{{ t.shares }}</td>
                          <td class="ta-r num" :class="t.pnl == null ? '' : toneOf(t.pnl)">
                            {{ t.pnl == null ? '—' : fmtMoney(t.pnl) }}
                          </td>
                          <td class="muted">{{ t.reason }}</td>
                        </tr>
                      </tbody>
                    </table>

                    <div class="block-title">口径说明</div>
                    <ul class="notes">
                      <li v-for="(n, i) in detail.backtest.notes" :key="i">{{ n }}</li>
                    </ul>
                  </div>
                  <div v-else class="empty">
                    这条策略还没有回测记录。
                    <el-button size="small" type="primary" plain @click="runBacktest(detail.id)">
                      按当前区间跑一遍
                    </el-button>
                  </div>

                </template>
                <div v-else class="empty">正在加载这条策略的历史数据…</div>
                </div>

                <div v-if="rightTab === 'paper'">
                  <template v-if="detail && detail.id === active?.id">
                  <div v-if="detail.paper" class="dt-body">
                    <div class="dt-strip">
                      <div>
                        <span class="k">净值</span>
                        <b class="num">{{ fmtMoney(detail.paper.summary.nav) }}</b>
                      </div>
                      <div>
                        <span class="k">累计盈亏</span>
                        <b class="num" :class="toneOf(detail.paper.summary.pnl)">
                          {{ fmtMoney(detail.paper.summary.pnl) }} · {{ fmtPct(detail.paper.summary.pnl_pct) }}
                        </b>
                      </div>
                      <div>
                        <span class="k">仓位</span>
                        <b class="num">{{ detail.paper.summary.position_ratio }}%</b>
                      </div>
                      <div>
                        <span class="k">已了结胜率</span>
                        <b class="num">{{ detail.paper.statistics.win_rate }}%</b>
                      </div>
                      <div>
                        <span class="k">进度</span>
                        <b class="num">{{ detail.paper.last_run ?? '未启动' }}</b>
                      </div>
                    </div>

                    <template v-if="detail.graduation">
                      <div class="block-title">毕业门槛 · 稳定才实盘</div>
                      <div class="adopt-box" :class="detail.graduation.ready ? 'adopt' : 'hold'">
                        <span class="chip" :class="detail.graduation.ready ? 'brand' : 'flat'">
                          {{ detail.graduation.ready ? '可小仓实盘' : '继续模拟' }}
                        </span>
                        <span class="adopt-reason">{{ detail.graduation.reason }}</span>
                      </div>
                      <ul class="adopt-checks">
                        <li v-for="c in detail.graduation.checks" :key="c.key">
                          <span class="tick" :class="c.pass ? 'ok' : 'no'">{{ c.pass ? '✓' : '✗' }}</span>
                          <span>{{ c.label }}</span>
                          <span class="muted num">实际 {{ c.value }}</span>
                        </li>
                      </ul>
                    </template>

                    <div class="block-title">
                      持仓
                      <span class="muted">{{ detail.paper.positions.length }} 只 · 第
                        {{ detail.paper.generation }} 代参数</span>
                    </div>
                    <table v-if="detail.paper.positions.length" class="dtable">
                      <thead>
                        <tr>
                          <th>标的</th>
                          <th class="ta-r">股数</th>
                          <th class="ta-r">成本</th>
                          <th class="ta-r">现价</th>
                          <th class="ta-r">浮动盈亏</th>
                          <th class="ta-r">止损</th>
                          <th class="ta-r">一档 / 二档止盈</th>
                        </tr>
                      </thead>
                      <tbody>
                        <tr v-for="h in detail.paper.positions" :key="h.code">
                          <td>{{ h.name }}<span class="num muted"> {{ h.code }}</span></td>
                          <td class="ta-r num">{{ h.shares }}</td>
                          <td class="ta-r num">{{ h.cost }}</td>
                          <td class="ta-r num">{{ h.price }}</td>
                          <td class="ta-r num" :class="toneOf(h.pnl)">
                            {{ fmtMoney(h.pnl) }} / {{ fmtPct(h.pnl_pct) }}
                          </td>
                          <td class="ta-r num down">{{ h.stop }}</td>
                          <td class="ta-r num">
                            <span class="up">{{ h.tp1 }}</span> / {{ h.tp2 }}
                            <i v-if="h.tp1_done" class="chip warn">已减一半</i>
                          </td>
                        </tr>
                      </tbody>
                    </table>
                    <div v-else class="empty sm">暂无持仓</div>

                    <section v-if="detail.paper.orders.length">
                      <div class="block-title">
                        待明日开盘成交
                      </div>
                      <div class="orders">
                        <span v-for="o in detail.paper.orders" :key="o.code" class="chip brand">
                          {{ o.name }} {{ o.code }}
                        </span>
                      </div>
                    </section>

                    <section>
                      <div class="block-title">今日计划卡</div>
                      <div class="mini-plans">
                        <div v-for="p in detail.paper.plans" :key="p.plan_id" class="mini-plan">
                          <div class="mp-head">
                            <b>{{ p.name }}</b>
                            <span class="num muted">{{ p.code }}</span>
                            <span class="p-status" :class="planStateTone(p)">
                              {{ planStateLabel(p) }}
                            </span>
                          </div>
                          <div class="mp-zones num">
                            建仓 {{ px(p.zones.entry.low) }}–{{ px(p.zones.entry.high) }} ·
                            {{ p.live_price ? '现价' : '参考价' }}
                            <b>{{ px(p.live_price ?? p.ref_price) }}</b> · 止损
                            <span class="down">{{ px(p.zones.stop.high) }}</span>
                            <template v-if="p.stop_distance_pct != null">
                              · 距止损 <span class="down">{{ fmtPct(p.stop_distance_pct) }}</span>
                            </template>
                          </div>
                          <div v-if="p.llm?.reason" class="mp-llm">模型：{{ p.llm.reason }}</div>
                        </div>
                        <div v-if="!detail.paper.plans.length" class="empty sm">暂无计划卡</div>
                      </div>
                    </section>

                    <div class="dt-foot">
                      <el-button size="small" type="primary" plain @click="rightTab = 'fills'">
                        查看成交（{{ detail.paper.trades.length }} 笔）
                      </el-button>
                      <el-button size="small" @click="resetPaper(detail.id)">清空这条策略的模拟盘</el-button>
                    </div>
                  </div>
                  <div v-else class="empty">
                    还没有模拟盘账户。
                    <el-button size="small" type="primary" plain @click="tick()">推进一格建账户</el-button>
                  </div>

                </template>
                <div v-else class="empty">正在加载…</div>
                </div>

                <div v-if="rightTab === 'evolution'">
                  <template v-if="detail && detail.id === active?.id">
                  <div v-if="detail.evolution" class="dt-body">
                    <div class="dt-strip">
                      <div>
                        <span class="k">进化后得分</span>
                        <b class="num up">{{ detail.evolution.best.score }}</b>
                      </div>
                      <div>
                        <span class="k">起点得分</span>
                        <b class="num">{{ detail.evolution.baseline.score }}</b>
                      </div>
                      <div>
                        <span class="k">提升</span>
                        <b class="num up">
                          {{ (detail.evolution.best.score - detail.evolution.baseline.score).toFixed(3) }}
                        </b>
                      </div>
                      <div>
                        <span class="k">耗时</span>
                        <b class="num">{{ detail.evolution.elapsed }}s</b>
                      </div>
                      <div>
                        <span class="k">已采纳代次</span>
                        <b class="num">第 {{ detail.paper?.generation ?? 0 }} 代</b>
                      </div>
                    </div>

                    <div class="block-title">
                      逐代最优 / 均值
                      <span class="muted">
                        得分看「赚得稳不稳」：收益/回撤比 + 胜率 + 仓位，减换手惩罚
                      </span>
                    </div>
                    <table class="dtable center">
                      <thead>
                        <tr>
                          <th>代</th>
                          <th>累计最优</th>
                          <th>本代最优</th>
                          <th>种群均值</th>
                          <th>区间收益</th>
                          <th>回撤</th>
                          <th>胜率</th>
                        </tr>
                      </thead>
                      <tbody>
                        <tr v-for="h in detail.evolution.history" :key="h.generation">
                          <td class="num">{{ h.generation }}</td>
                          <td class="num up">{{ h.sofar_score ?? h.best_score }}</td>
                          <td class="num">{{ h.best_score }}</td>
                          <td class="num">{{ h.mean_score }}</td>
                          <td class="num" :class="toneOf(h.best?.total_return)">
                            {{ pct(h.best?.total_return) }}
                          </td>
                          <td class="num down">{{ pct(h.best?.max_drawdown) }}</td>
                          <td class="num">
                            {{ h.best?.win_rate != null ? `${h.best.win_rate}%` : '—' }}
                          </td>
                        </tr>
                      </tbody>
                    </table>

                    <template v-if="detail.evolution.holdout">
                      <div class="block-title">
                        样本外验证
                        <span class="muted">
                          {{ detail.evolution.holdout.start }} → {{ detail.evolution.holdout.end }} ·
                          {{ detail.evolution.holdout.days }} 个交易日，没参与搜索
                        </span>
                      </div>
                      <table class="dtable center">
                        <thead>
                          <tr>
                            <th>口径</th>
                            <th>原始策略</th>
                            <th>进化后</th>
                            <th>差距</th>
                          </tr>
                        </thead>
                        <tbody>
                          <tr>
                            <td>得分</td>
                            <td class="num">{{ detail.evolution.holdout.baseline.score.toFixed(4) }}</td>
                            <td class="num up">{{ detail.evolution.holdout.best.score.toFixed(4) }}</td>
                            <td class="num" :class="toneOf(detail.evolution.holdout.edge)">
                              {{ detail.evolution.holdout.edge >= 0 ? '+' : ''
                              }}{{ detail.evolution.holdout.edge.toFixed(4) }}
                            </td>
                          </tr>
                          <tr>
                            <td>区间收益</td>
                            <td class="num">{{ pct(detail.evolution.holdout.baseline.total_return) }}</td>
                            <td class="num">{{ pct(detail.evolution.holdout.best.total_return) }}</td>
                            <td class="muted">—</td>
                          </tr>
                          <tr>
                            <td>最大回撤</td>
                            <td class="num down">
                              {{ pct(detail.evolution.holdout.baseline.max_drawdown) }}
                            </td>
                            <td class="num down">
                              {{ pct(detail.evolution.holdout.best.max_drawdown) }}
                            </td>
                            <td class="muted">—</td>
                          </tr>
                          <tr>
                            <td>胜率</td>
                            <td class="num">
                              {{ detail.evolution.holdout.baseline.win_rate ?? '—' }}%
                            </td>
                            <td class="num">{{ detail.evolution.holdout.best.win_rate ?? '—' }}%</td>
                            <td class="muted">—</td>
                          </tr>
                        </tbody>
                      </table>
                      <p class="dt-hint">
                        <span
                          class="chip"
                          :class="holdoutTone(detail.evolution.holdout.level)"
                        >{{ holdoutLabel(detail.evolution.holdout.level) }}</span>
                      </p>
                    </template>

                    <template v-if="detail.evolution.adoption">
                      <div class="block-title">
                        该不该采纳
                      </div>
                      <div class="adopt-box" :class="detail.evolution.adoption.action">
                        <span class="chip" :class="detail.evolution.adoption.action === 'adopt' ? 'brand' : 'flat'">
                          {{ detail.evolution.adoption.action === 'adopt' ? '建议采纳' : '暂不采纳' }}
                        </span>
                        <span class="adopt-reason">{{ detail.evolution.adoption.reason }}</span>
                      </div>
                      <ul class="adopt-checks">
                        <li v-for="c in detail.evolution.adoption.checks" :key="c.key">
                          <span class="tick" :class="c.pass ? 'ok' : 'no'">{{ c.pass ? '✓' : '✗' }}</span>
                          <span>{{ c.label }}</span>
                          <span class="muted num">实际 {{ c.value }}</span>
                        </li>
                      </ul>
                    </template>

                    <div class="block-title">参数对比</div>
                    <table class="dtable center">
                      <thead>
                        <tr>
                          <th>参数</th>
                          <th>起点</th>
                          <th>进化后</th>
                          <th>变化</th>
                        </tr>
                      </thead>
                      <tbody>
                        <tr v-for="g in genomeRows" :key="g.key">
                          <td>{{ g.label }}</td>
                          <td class="num">
                            {{ g.kind === 'weight' ? `${(g.before * 100).toFixed(1)}%` : g.before }}
                          </td>
                          <td class="num">
                            {{ g.kind === 'weight' ? `${(g.after * 100).toFixed(1)}%` : g.after }}
                          </td>
                          <td class="num" :class="toneOf(g.after - g.before)">
                            {{ g.after - g.before >= 0 ? '+' : ''
                            }}{{
                              g.kind === 'weight'
                                ? `${((g.after - g.before) * 100).toFixed(1)}%`
                                : (g.after - g.before).toFixed(2)
                            }}
                          </td>
                        </tr>
                      </tbody>
                    </table>

                    <ul class="notes">
                      <li v-for="(n, i) in detail.evolution.notes" :key="i">{{ n }}</li>
                    </ul>

                    <template v-if="evoSpec">
                      <div class="block-title">
                        进化产物 · 最终策略
                        <span class="muted">
                          这份就是搜索出来的完整定义；采纳后原样写进账户，下一次选股开始生效
                        </span>
                      </div>

                      <div class="spec-card">
                        <div class="spec-head">
                          <b>{{ specName }}</b>
                          <span class="muted">{{ specDesc }}</span>
                        </div>

                        <div class="spec-grid">
                          <div v-for="r in specRows" :key="r.key" class="spec-cell">
                            <span class="k">{{ r.label }}</span>
                            <span class="v num">{{ r.value }}</span>
                          </div>
                        </div>

                        <div class="spec-cols">
                          <div>
                            <div class="spec-sub">更看重什么</div>
                            <div v-for="w in specWeights" :key="w.key" class="w-row">
                              <span class="w-name">{{ w.label }}</span>
                              <span class="w-bar"><i :style="{ width: `${w.width}%` }" /></span>
                              <span class="w-tone">{{ w.tone }}</span>
                              <span class="w-val num">{{ w.value }}</span>
                            </div>
                          </div>
                          <div>
                            <div class="spec-sub">买票门槛</div>
                            <div v-for="f in specFilters" :key="f.key" class="f-row">
                              <span class="f-name">{{ f.text }}</span>
                            </div>
                            <p v-if="!specFilters.length" class="muted">不设硬门槛</p>
                          </div>
                        </div>

                        <div class="spec-foot">
                          <el-button size="small" plain @click="copySpec">复制定义 JSON</el-button>
                          <el-button size="small" plain @click="exportSpec">写入知识库</el-button>
                        </div>
                      </div>
                    </template>

                    <div class="dt-foot">
                      <el-button size="small" type="primary" @click="applyEvolution(detail.id)">
                        采纳这组参数
                      </el-button>
                      <el-button size="small" :disabled="!!evo?.running" @click="startEvolve(detail.id)">
                        再搜一轮
                      </el-button>
                    </div>
                  </div>
                  <div v-else class="empty">
                    还没有进化记录。
                    <el-button size="small" type="primary" plain @click="startEvolve(detail.id)">
                      开始遗传搜索
                    </el-button>
                  </div>

                </template>
                <div v-else class="empty">正在加载…</div>
                </div>

              </template>

              <div v-if="rightTab === 'docs'" class="docs-pane">
                <KnowledgeView embedded />
              </div>
            </div>
          </div>
        </section>
      </section>
    </div>

    <el-drawer
      v-model="planOpen"
      :title="planDetail ? `${planDetail.name} · 计划详情` : '计划详情'"
      size="420px"
      direction="rtl"
    >
      <template v-if="planDetail">
        <div class="pd-ident">
          <div class="pd-l">
            <span class="pd-code num">{{ planDetail.code }}</span>
            <span class="pd-ind">{{ planDetail.industry || '—' }}</span>
          </div>
          <div class="pd-r">
            <span class="pd-price num">{{ px(planDetail.live_price ?? planDetail.ref_price) }}</span>
            <span class="pd-hint">{{ planDetail.live_price ? '现价' : '参考价' }}</span>
          </div>
        </div>

        <div class="pd-status">
          <span class="pill" :class="planStateTone(planDetail)">
            {{ planStateLabel(planDetail) }}
          </span>
          <span class="chip">{{ planDetail.strategy_name }}</span>
          <span class="chip">{{ planDetail.signal_label }}</span>
          <span v-if="planDetail.llm?.verdict === 'skip'" class="chip warn">模型否决</span>
        </div>

        <section v-if="planDetail.playbook?.length" class="pd-block">
          <div class="pd-title">明日操作</div>
          <PlayBook :steps="planDetail.playbook" />
        </section>

        <section class="pd-block">
          <div class="pd-title">价格区间</div>
          <div class="pd-grid">
            <div><span class="k">参考价</span><b class="num">{{ px(planDetail.ref_price) }}</b></div>
            <div>
              <span class="k">买点</span>
              <b class="num">
                <template v-if="planDetail.entry_rule">{{ planDetail.entry_rule }}</template>
                <template v-else>
                  {{ px(planDetail.zones.entry.low) }} – {{ px(planDetail.zones.entry.high) }}
                </template>
              </b>
            </div>
            <div><span class="k">止损</span><b class="num down">{{ px(planDetail.zones.stop.high) }}</b></div>
            <div>
              <span class="k">距止损</span>
              <b class="num down">
                {{ planDetail.stop_distance_pct == null ? '—' : fmtPct(planDetail.stop_distance_pct) }}
              </b>
            </div>
            <div>
              <span class="k">第一目标</span>
              <b class="num up">{{ px(planDetail.zones.target[0]?.high) }}</b>
            </div>
            <div>
              <span class="k">第二目标</span>
              <b class="num up">{{ px(planDetail.zones.target[1]?.high) }}</b>
            </div>
          </div>
          <p v-if="planDetail.zones.add?.condition" class="pd-note">
            加仓：{{ planDetail.zones.add.condition }}
          </p>
        </section>

        <section class="pd-block">
          <div class="pd-title">仓位与风险</div>
          <div class="pd-grid">
            <div><span class="k">计划股数</span><b class="num">{{ planDetail.sizing.shares.toLocaleString() }} 股</b></div>
            <div><span class="k">占总仓</span><b class="num">{{ planDetail.sizing.weight_pct }}%</b></div>
            <div><span class="k">单笔风险</span><b class="num">{{ planDetail.sizing.risk_per_trade_pct }}%</b></div>
            <div><span class="k">最大亏损</span><b class="num down">{{ fmtMoney(planDetail.sizing.max_loss, 0) }}</b></div>
            <div><span class="k">盈亏比</span><b class="num">{{ planDetail.rr }}</b></div>
            <div><span class="k">时间止损</span><b class="num">{{ planDetail.time_stop_days }} 个交易日</b></div>
          </div>
        </section>

        <section class="pd-block">
          <div class="pd-title">计划说明</div>
          <div class="pd-kv"><span class="k">生成日</span><span class="v num">{{ planDetail.as_of }}</span></div>
          <div class="pd-kv"><span class="k">可执行日</span><span class="v num">{{ planDetail.executable_from }}</span></div>
          <div class="pd-kv"><span class="k">置信度</span><span class="v num">{{ planDetail.confidence }}</span></div>
          <div v-if="planDetail.rank" class="pd-kv">
            <span class="k">选股排名</span><span class="v num">第 {{ planDetail.rank }} 名</span>
          </div>
          <div v-if="planDetail.score != null" class="pd-kv">
            <span class="k">综合得分</span><span class="v num">{{ planDetail.score }}</span>
          </div>
        </section>

        <section v-if="planDetail.reason?.positive?.length" class="pd-block">
          <div class="pd-title">入选理由</div>
          <ul class="pd-list">
            <li v-for="(r, i) in planDetail.reason.positive" :key="`p${i}`">{{ r }}</li>
          </ul>
        </section>

        <section v-if="planDetail.reason?.negative?.length" class="pd-block">
          <div class="pd-title">风险点</div>
          <ul class="pd-list warn">
            <li v-for="(r, i) in planDetail.reason.negative" :key="`n${i}`">{{ r }}</li>
          </ul>
        </section>

        <section v-if="planDetail.invalidation?.length" class="pd-block">
          <div class="pd-title">失效条件</div>
          <ul class="pd-list">
            <li v-for="(r, i) in planDetail.invalidation" :key="`i${i}`">{{ r }}</li>
          </ul>
        </section>

        <section v-if="planDetail.llm?.reason" class="pd-block">
          <div class="pd-title">模型复核</div>
          <p class="pd-note">{{ planDetail.llm.reason }}</p>
        </section>

        <div class="pd-foot">
          <el-button @click="openStock(planDetail.code)">打开行情</el-button>
          <el-button type="primary" @click="planOpen = false">知道了</el-button>
        </div>
      </template>
    </el-drawer>

    <StrategyEditor
      v-model="editorOpen"
      :fields="fields"
      :editing="editing"
      :preset="null"
      @saved="onSaved"
    />
  </div>
</template>

<style scoped>
.lab {
  display: flex;
  flex-direction: column;
  gap: 16px;
  flex: 1;
  min-height: 0;
}

/* ---------------------------------------------------------------- 进度 */
.progress {
  padding: 12px 16px 13px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.pg-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
}

.pg-title {
  font-size: 12.5px;
  font-weight: 650;
}

.pg-best {
  font-size: 11px;
  color: var(--af-ink-3);
}

.head-tools {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

/* ---------------------------------------------------------------- 页签 */
/* 页签条压在卡片顶边：右栏内容很长（测试收益几千像素），要换页签不用先滚回顶部。
   卡片本身得放开 overflow，否则 sticky 认的是卡片这个不滚动的容器。 */
.lab-main {
  overflow: visible;
}

.tag-bar {
  position: sticky;
  top: 0;
  z-index: 3;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 14px;
  padding: 4px 0;
  background: var(--af-surface);
}

.tag-btns {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  min-width: 0;
}

.tag-btn {
  cursor: pointer;
  user-select: none;
}

.tag-content {
  overflow: visible;
}

.plans-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 10px;
  font-size: 11.5px;
  color: var(--af-ink-3);
}

.plans-bar :deep(.el-radio-group) {
  margin-left: auto;
}

/* ---------------------------------------------------------------- 计划卡 */
.pgroup + .pgroup {
  margin-top: 14px;
}

.pg-row {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
  margin-bottom: 8px;
  padding: 0 2px;
}

.pg-name {
  font-size: 12.5px;
  font-weight: 660;
}

.pg-run {
  margin-left: auto;
  font-size: 10.5px;
}

.pcards {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: 10px;
}

.pcard {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px 14px;
  border: 1px solid var(--af-border-strong);
  border-radius: 10px;
  background: var(--af-surface);
  cursor: pointer;
  transition: border-color 0.12s ease, background 0.12s ease;
}

.pcard:hover {
  border-color: color-mix(in srgb, var(--af-brand) 34%, var(--af-border-strong));
  background: color-mix(in srgb, var(--af-brand) 2%, var(--af-surface));
}

/* 卡片右上角那个跳行情的小按钮：整卡点击已经给了详情，跳转必须显式 */
.pcard-jump {
  display: grid;
  place-items: center;
  width: 20px;
  height: 20px;
  padding: 0;
  border: 1px solid var(--af-border);
  border-radius: 5px;
  background: var(--af-surface-2);
  color: var(--af-ink-3);
  font-size: 11px;
  cursor: pointer;
  transition: border-color 0.12s ease, color 0.12s ease;
}

.pcard-jump:hover {
  border-color: color-mix(in srgb, var(--af-brand) 40%, var(--af-border));
  color: var(--af-brand);
}

.pcard-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
}

.pcard-stock {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  min-width: 0;
}

.pcard-name {
  font-size: 14px;
  font-weight: 650;
  color: var(--af-ink);
  transition: color 0.12s ease;
}

.pcard-code {
  font-size: 11px;
  color: var(--af-ink-3);
}

.pcard-tags {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 4px;
}

.pcard-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
  font-size: 11px;
}

.pcard-meta .dot {
  color: var(--af-ink-4);
}

.pcard-metrics {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px 10px;
  padding: 8px 0;
  border-top: 1px solid var(--af-border);
  border-bottom: 1px solid var(--af-border);
}

.pcard-metrics > div {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.pcard-metrics .k {
  font-size: 10.5px;
  color: var(--af-ink-3);
}

.pcard-metrics b {
  font-size: 12.5px;
  font-weight: 650;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.pcard-order {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 6px;
  line-height: 1.4;
}

.x2 {
  height: 18px;
  font-size: 10px;
  padding: 0 5px;
}

.p-status {
  font-size: 11.5px;
  font-weight: 550;
  white-space: nowrap;
}

.p-order {
  font-size: 10.5px;
  color: var(--af-ink-2);
}

.p-llm {
  margin: 0;
  max-width: 100%;
  font-size: 10.5px;
  line-height: 1.4;
  color: var(--af-ink-2);
  opacity: 0.85;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pcard-foot {
  display: flex;
  justify-content: flex-end;
}

.pcard-script {
  display: flex;
  flex-direction: column;
  gap: 5px;
  padding-top: 8px;
  border-top: 1px dashed var(--af-border);
}

.pcard-script-title {
  font-size: 10px;
  color: var(--af-ink-3);
  letter-spacing: 0.02em;
}

/* ---------------------------------------------------------------- 计划卡详情抽屉 */
.pd-ident {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--af-border);
}

.pd-l {
  display: flex;
  align-items: baseline;
  gap: 8px;
}

.pd-code {
  font-size: 16px;
  font-weight: 650;
  letter-spacing: -0.01em;
}

.pd-ind {
  font-size: 11.5px;
  color: var(--af-ink-3);
}

.pd-r {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 1px;
}

.pd-price {
  font-size: 16px;
  font-weight: 650;
}

.pd-hint {
  font-size: 10.5px;
  color: var(--af-ink-4);
}

.pd-status {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 12px 0 4px;
}

.pd-block {
  padding: 12px 0;
  border-bottom: 1px dashed var(--af-border);
}

.pd-block:last-of-type {
  border-bottom: 0;
}

.pd-title {
  font-size: 11px;
  font-weight: 600;
  color: var(--af-ink-4);
  letter-spacing: 0.04em;
  margin-bottom: 8px;
}

.pd-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px 14px;
}

.pd-grid > div {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.pd-grid .k,
.pd-kv .k {
  font-size: 11px;
  color: var(--af-ink-4);
}

.pd-grid b {
  font-size: 13px;
  font-weight: 600;
}

.pd-kv {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  padding: 3px 0;
  font-size: 12.5px;
}

.pd-kv .v {
  color: var(--af-ink-2);
}

.pd-note {
  margin: 8px 0 0;
  font-size: 12px;
  line-height: 1.7;
  color: var(--af-ink-3);
}

.pd-list {
  margin: 0;
  padding-left: 16px;
  font-size: 12px;
  line-height: 1.8;
  color: var(--af-ink-2);
}

.pd-list.warn {
  color: var(--af-warn);
}

.pd-foot {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  padding-top: 14px;
}

.p-status.up {
  color: var(--af-up);
}

.p-status.down {
  color: var(--af-down);
}

.p-status.flat {
  color: var(--af-ink-2);
}

.p-status.brand {
  color: var(--af-brand);
}

.ta-r {
  text-align: right;
}

.p-legend {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 10px;
  font-size: 11px;
  color: var(--af-ink-3);
}

.pl-note {
  margin-left: auto;
}

.p-code {
  font-size: 10.5px;
  color: var(--af-ink-3);
  margin-top: 1px;
}

.docs-pane {
  min-height: 480px;
}

.fills-pane {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.fill-block {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.exec-day {
  border: 1px solid var(--af-border);
  border-radius: 10px;
  padding: 10px 12px;
  background: var(--af-surface-2);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.exec-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  font-size: 12.5px;
}

.skip-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
}

.linkish {
  border: 0;
  background: none;
  padding: 0;
  font: inherit;
  color: inherit;
  cursor: pointer;
  text-align: left;
}

.linkish:hover {
  color: var(--af-brand);
}

.empty {
  padding: 34px 16px;
  text-align: center;
  color: var(--af-ink-3);
  font-size: 12.5px;
  line-height: 1.8;
}

.empty.sm {
  padding: 16px;
  font-size: 11.5px;
}

/* ---------------------------------------------------------------- 详情 */
.dt {
  min-height: 200px;
}

.dt-body {
  display: flex;
  flex-direction: column;
}

.dt-strip {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 1px;
  background: var(--af-border);
  border: 1px solid var(--af-border);
  border-radius: 9px;
  overflow: hidden;
  margin-bottom: 4px;
}

.dt-strip > div {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 10px 12px;
  background: var(--af-surface);
  min-width: 0;
}

.dt-strip .k {
  font-size: 10.5px;
  color: var(--af-ink-3);
}

.dt-strip b {
  font-size: 15px;
  font-weight: 660;
  letter-spacing: -0.02em;
  white-space: nowrap;
}

.block-title {
  display: flex;
  align-items: baseline;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 12px;
  font-weight: 650;
  color: var(--af-ink-2);
  margin: 18px 0 9px;
}

.block-title .muted {
  font-weight: 400;
  font-size: 11px;
}

.mgrid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 1px;
  background: var(--af-border);
  border: 1px solid var(--af-border);
  border-radius: 8px;
  overflow: hidden;
}

.mgrid > div {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 9px 11px;
  background: var(--af-surface);
}

.mgrid span {
  font-size: 10.5px;
  color: var(--af-ink-3);
}

.mgrid b {
  font-size: 13px;
  font-weight: 620;
}

.mgrid .dt-sub {
  font-size: 10px;
  font-style: normal;
  color: var(--af-ink-3);
}

.wg {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.wg-row {
  display: grid;
  grid-template-columns: minmax(88px, 1.2fr) 1fr auto 44px;
  align-items: center;
  gap: 8px;
  font-size: 11.5px;
}

.wg-label {
  color: var(--af-ink-2);
}

.wg-bar {
  height: 5px;
  border-radius: 3px;
  background: var(--af-surface-3);
  overflow: hidden;
}

.wg-bar i {
  display: block;
  height: 100%;
  background: var(--af-brand);
  border-radius: 3px;
}

.wg-row .num {
  text-align: right;
  color: var(--af-ink-2);
}

.drops {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.drop {
  display: flex;
  align-items: baseline;
  gap: 8px;
  font-size: 11.5px;
  padding: 7px 10px;
  border-radius: 7px;
  background: var(--af-surface-2);
  color: var(--af-ink-2);
}

.drop b {
  font-weight: 620;
}

.drop .num {
  color: var(--af-warn);
}

.drop-why {
  color: var(--af-ink-3);
  font-size: 11px;
}

.dtable {
  width: 100%;
  border-collapse: collapse;
  font-size: 11.5px;
}

.dtable th {
  text-align: left;
  font-size: 10.5px;
  font-weight: 550;
  color: var(--af-ink-3);
  background: var(--af-surface-2);
  padding: 7px 10px;
  border-bottom: 1px solid var(--af-border);
  white-space: nowrap;
}

.dtable td {
  padding: 7px 10px;
  border-bottom: 1px solid var(--af-border);
  white-space: nowrap;
}

.dtable tr:last-child td {
  border-bottom: 0;
}

/* 逐代曲线、样本外、参数对比：列宽均分 + 居中，按行比数值时眼睛不用左右横跳 */
.dtable.center {
  table-layout: fixed;
}

.dtable.center th,
.dtable.center td {
  text-align: center;
}

.spec-card {
  border: 1px solid var(--af-border);
  border-radius: var(--af-radius-sm);
  background: var(--af-surface-2);
  padding: 12px 14px;
}

.spec-head {
  display: flex;
  align-items: baseline;
  gap: 10px;
  padding-bottom: 10px;
  border-bottom: 1px dashed var(--af-border);
}

.spec-head b {
  font-size: 13px;
}

.spec-head .muted {
  flex: 1;
}

.spec-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px 14px;
  padding: 12px 0;
}

.spec-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.spec-cell .k {
  font-size: 10.5px;
  color: var(--af-ink-3);
}

.spec-cell .v {
  font-size: 12.5px;
  font-weight: 600;
  overflow-wrap: anywhere;
}

.spec-cols {
  display: grid;
  grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr);
  gap: 18px;
  padding: 12px 0 4px;
  border-top: 1px dashed var(--af-border);
}

.spec-sub {
  font-size: 11px;
  color: var(--af-ink-3);
  margin-bottom: 6px;
}

.w-row {
  display: grid;
  grid-template-columns: minmax(72px, 1.1fr) 1fr auto 40px;
  align-items: center;
  gap: 8px;
  font-size: 11.5px;
  padding: 2px 0;
}

.w-name {
  color: var(--af-ink-2);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.w-bar {
  height: 5px;
  border-radius: 3px;
  background: var(--af-surface-3);
  overflow: hidden;
}

.w-bar i {
  display: block;
  height: 100%;
  border-radius: 3px;
  background: var(--af-brand);
}

.w-val {
  text-align: right;
  color: var(--af-ink-2);
}

.f-row {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  padding: 2px 0;
  font-size: 11.5px;
}

.f-name {
  color: var(--af-ink-2);
}

.spec-foot {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  padding-top: 10px;
  border-top: 1px dashed var(--af-border);
}

.notes {
  margin: 0;
  padding-left: 17px;
  font-size: 11.5px;
  line-height: 1.85;
  color: var(--af-ink-2);
}

.dt-hint {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin: 0;
  font-size: 11.5px;
  line-height: 1.8;
  color: var(--af-ink-3);
}

.dt-hint .chip {
  flex: none;
  margin-top: 2px;
}

.adopt-box {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--af-surface-2);
  font-size: 12px;
  line-height: 1.7;
}

.adopt-box.adopt {
  background: var(--af-brand-soft);
}

.adopt-reason {
  color: var(--af-ink-2);
}

.adopt-checks {
  margin: 8px 0 0;
  padding: 0;
  list-style: none;
  display: grid;
  gap: 4px;
  font-size: 11.5px;
}

.adopt-checks li {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--af-ink-2);
}

.adopt-checks .tick {
  width: 12px;
  flex: none;
  font-weight: 700;
}

/* 通过/未通过不用红绿——那两色在这个系统里只表示涨跌。
   蓝=通过、橙=需要注意，语义清楚且不跟行情撞色。 */
.adopt-checks .tick.ok {
  color: var(--af-brand);
}

.adopt-checks .tick.no {
  color: var(--af-warn);
}

.orders {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}

.mini-plans {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.mini-plan {
  padding: 8px 11px;
  border: 1px solid var(--af-border);
  border-radius: 8px;
  background: var(--af-surface);
}

.mp-head {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
}

.mp-head .p-status {
  margin-left: auto;
}

.mp-zones {
  margin-top: 3px;
  font-size: 11px;
  color: var(--af-ink-3);
}

.mp-llm {
  margin-top: 2px;
  font-size: 11px;
  color: var(--af-ink-2);
}

.dt-foot {
  display: flex;
  gap: 8px;
  margin-top: 22px;
  padding-top: 14px;
  border-top: 1px solid var(--af-border);
}

/* ---------------------------------------------------------------- 响应式 */
@media (max-width: 1199px) {
  .mgrid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .dt-strip {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

@media (max-width: 767px) {
  .dt-strip {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .spec-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .spec-cols {
    grid-template-columns: minmax(0, 1fr);
    gap: 12px;
  }
  .w-row {
    grid-template-columns: 84px 1fr 44px;
  }
}

/* ---------------------------------------------------------------- 两栏 */
/* 左栏固定宽度、右栏吃掉剩余：左栏只有名字和两三个数字，给它 236px 刚好，
   再宽就是在浪费右侧净值曲线的地方。
   整页改成两栏各自滚动：左栏一直占满一屏，右栏内容再长也只在自己的框里滚。
   用 sticky 做过一版——右栏滚到底时左栏会被容器底部顶上去，压在数据状态条下面。 */
.split {
  display: grid;
  grid-template-columns: 236px minmax(0, 1fr);
  gap: 14px;
  flex: 1;
  min-height: 0;
}

.side {
  display: flex;
  flex-direction: column;
  gap: 8px;
  height: 100%;
  min-height: 0;
  padding: 12px 10px 10px;
}

.side-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  padding: 0 2px;
  font-size: 11px;
}

/* 列表吃掉中间的高度，策略多了自己滚，头尾不动 */
.slist {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  margin: 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.sitem {
  position: relative;
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 10px;
  border: 1px solid var(--af-border-strong);
  border-radius: 8px;
  background: var(--af-surface);
  cursor: pointer;
}

.sitem:hover {
  border-color: var(--af-brand);
  background: var(--af-surface-2);
}

.sitem.active {
  border-color: var(--af-brand);
  background: var(--af-brand);
  color: #fff;
}

.sitem.active .si-name,
.sitem.active .si-meta,
.sitem.active .si-meta .dot,
.sitem.active .muted,
.sitem.active .up,
.sitem.active .down,
.sitem.active .flat {
  color: #fff;
}

.sitem.active .si-grab {
  color: rgba(255, 255, 255, 0.72);
}

.sitem.active .si-op {
  color: rgba(255, 255, 255, 0.82);
}

.sitem.active .si-op:hover {
  background: rgba(255, 255, 255, 0.18);
  color: #fff;
}

.sitem.active .chip.brand {
  background: rgba(255, 255, 255, 0.2);
  color: #fff;
}

.sitem.sall {
  margin-bottom: 2px;
}

.sitem.dragging {
  opacity: 0.45;
}

/* 拖到谁身上就在谁头上画一条线：整块高亮会让人以为「已经放进去了」 */
.sitem.drop-before {
  box-shadow: 0 -2px 0 0 var(--af-brand);
}

.si-grab {
  flex: none;
  width: 14px;
  display: grid;
  place-items: center;
  font-size: 12px;
  line-height: 1;
  letter-spacing: -1px;
  color: var(--af-ink-3);
  cursor: grab;
  user-select: none;
}

.si-body {
  flex: 1;
  min-width: 0;
}

.si-top {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
  /* 给右上角两颗图标留位置：名字再长也不会钻到图标底下 */
  padding-right: 42px;
}

.si-name {
  font-size: 12.5px;
  font-weight: 620;
}

.si-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 3px;
  margin-top: 2px;
  font-size: 11px;
  color: var(--af-ink-2);
}

.si-meta .dot {
  color: var(--af-ink-3);
}

/* 编辑 / 删除常驻在右上角。只留图标——「编辑」「删除」两个词叠起来比整行内容
   还宽，位置还随内容长度浮动。文字挪进 tooltip。
   绝对定位而不是占位：图标不参与这一行的排版，名字和涨跌幅的左边永远对齐。 */
.si-ops {
  position: absolute;
  top: 4px;
  right: 4px;
  display: flex;
  gap: 1px;
}

.si-op {
  width: 20px;
  height: 20px;
  display: grid;
  place-items: center;
  padding: 0;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--af-ink-3);
  font-size: 13px;
  cursor: pointer;
}

.si-op:hover {
  background: var(--af-surface-3);
  color: var(--af-ink);
}

.si-op.danger:hover {
  color: var(--af-warn);
}

.side-foot {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding-top: 8px;
  border-top: 1px solid var(--af-border);
}

/* 添加策略是左栏唯一的写操作，做得比普通小按钮高一档，别让人找 */
.side-add {
  width: 100%;
  height: 36px;
  font-size: 12.5px;
  font-weight: 600;
}

/* ---------------------------------------------------------------- 运行参数 */
/* 回测区间与进化规模挂在页签行右侧：换策略即换参数，不另占一行。 */
.run-cfg {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-left: auto;
  font-size: 11.5px;
}

.rc-k {
  color: var(--af-ink-3);
}

.rc-x {
  margin: 0 -2px;
  color: var(--af-ink-3);
}

.rc-sep {
  width: 1px;
  height: 12px;
  margin: 0 4px;
  background: var(--af-border-strong);
}

.main {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
  height: 100%;
  overflow-y: auto;
  /* 滚动条贴着卡片右缘，不给面板留一道 6px 的空白 */
  padding-right: 2px;
}

/* 不给这条，flex 会先把每张卡片压扁到刚好塞满，而不是让它们正常排出去滚动 */
.main > * {
  flex: none;
}

/* 收益概览这种短内容撑不满一屏，卡片别缩在半空：右栏只有这一块，让它吃掉剩余高度 */
.main > .lab-main {
  flex: 1 0 auto;
}

/* 单策略头：名称贴左缘，不跟 body 多出一截右缩进 */
.lab-main > .panel-head {
  padding-left: 12px;
  padding-right: 12px;
}

/* 收益概览七格：这一页的全部内容就是这些数，所以比页签外的紧凑版留白更大 */
.mh-strip {
  grid-template-columns: repeat(7, minmax(0, 1fr));
}

.mh-strip > div {
  gap: 4px;
  padding: 14px 14px 15px;
}

.mh-strip b {
  font-size: 17px;
}

.ov-note {
  margin: 10px 0 0;
  font-size: 11px;
  color: var(--af-ink-4);
}

.overview-pane {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.rule-block {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.rule-chips,
.scard-rules {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.rule-chip {
  display: inline-flex;
  align-items: center;
  padding: 3px 9px;
  border-radius: 6px;
  background: var(--af-brand-soft);
  color: var(--af-brand);
  font-size: 11.5px;
  font-weight: 550;
  line-height: 1.35;
}

.trade-rules {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px 14px;
}

.tr-row {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.tr-row .k {
  font-size: 10.5px;
  color: var(--af-ink-3);
}

.tr-row .v {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--af-ink-2);
  line-height: 1.35;
}

.wg-tone,
.w-tone {
  font-size: 10.5px;
  color: var(--af-ink-3);
  white-space: nowrap;
}

.muted.sm {
  margin: 0;
  font-size: 11.5px;
}

/* ---------------------------------------------------------------- 策略卡片 */
.scards {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
  gap: 12px;
}

.scard {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px 14px;
  border: 1px solid var(--af-border-strong);
  border-radius: 10px;
  background: var(--af-surface);
  cursor: pointer;
  transition: border-color 0.12s ease, box-shadow 0.12s ease;
}

.scard:hover {
  border-color: var(--af-brand);
  box-shadow: var(--af-shadow-1);
}

.scard-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
}

.scard-title {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px;
  min-width: 0;
}

.scard-name {
  font-size: 14px;
  font-weight: 650;
}

/* 右上角「详情」：原先这里放的是迷你净值曲线，读不出量级还占掉标题右侧，
   换成一个显式入口——曲线本身在详情页里有完整的一张。 */
.scard-open {
  flex: none;
  padding: 2px 6px;
}

.scard-open-ic {
  margin-left: 1px;
  font-size: 10px;
}

/* 卡片里的文字按钮（右上角详情 + 底部三个操作）统一成一套：同字号、同颜色、
   同 hover。以前底部两个带边框、两个纯文字，还有一个被挤到第二行。 */
.scard-open,
.scard-ops :deep(.el-button) {
  margin-left: 0;
  padding: 4px 6px;
  font-size: 11.5px;
  font-weight: 550;
  color: var(--af-brand);
}

.scard-open:hover,
.scard-ops :deep(.el-button:hover) {
  color: var(--af-brand);
  background: color-mix(in srgb, var(--af-brand) 8%, transparent);
}

.scard-desc {
  margin: 0;
  font-size: 11.5px;
  color: var(--af-ink-3);
  line-height: 1.4;
}

.scard-rules {
  margin-top: 2px;
}

.scard-metrics {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px 10px;
  padding: 8px 0;
  border-top: 1px solid var(--af-border);
  border-bottom: 1px solid var(--af-border);
}

.scard-metrics > div {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.scard-metrics .k {
  font-size: 10.5px;
  color: var(--af-ink-3);
}

.scard-metrics b {
  font-size: 13px;
  font-weight: 650;
  white-space: nowrap;
}

/* 一排操作必须保持一行：换行之后「详情」会被挤到第二行，看起来像两种层级的按钮。
   卡片最窄 320px，去掉重复的「详情」之后三个按钮有余量。 */
.scard-ops {
  display: flex;
  flex-wrap: nowrap;
  align-items: center;
  gap: 2px;
}

@media (max-width: 1439px) {
  .mh-strip {
    grid-template-columns: repeat(4, minmax(0, 1fr));
  }
}

@media (max-width: 1023px) {
  /* 窄屏回到普通文档流：左栏横过来变成一条，右栏跟着页面一起滚，
     堆两个独立滚动区在手机上只会打架。 */
  .lab {
    flex: none;
  }
  .split {
    grid-template-columns: minmax(0, 1fr);
  }
  .side {
    height: auto;
  }
  .slist {
    flex: none;
    flex-direction: row;
    overflow-x: auto;
    overflow-y: hidden;
  }
  .sitem {
    flex: none;
    max-width: 190px;
  }
  .si-ops {
    display: none;
  }
  .scards,
  .pcards {
    grid-template-columns: minmax(0, 1fr);
  }
  .main {
    height: auto;
    overflow: visible;
    padding-right: 0;
  }
  .panel-body.flush {
    overflow-x: auto;
  }
}

@media (max-width: 767px) {
  .mh-strip {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
