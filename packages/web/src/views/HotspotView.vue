<script setup lang="ts">
/**
 * 市场热点：今天在炒什么、为什么炒、谁在带头。
 *
 * 三块内容按「从叙事到证据」排：主线（今天讲的是什么故事，带催化与龙头）→
 * 板块强度（谁真的强，1~20 日窗口）→ 涨停龙头（谁在领涨）。周期不是一个
 * 独立区块，而是每个板块上的一个标签——「启动了」还是「退潮了」脱离具体
 * 对象就没有意义。
 *
 * 盘中与收盘是两套口径：盘中板块榜由全市场实时网格自算（只有「今日」一个
 * 窗口，多日窗口要板块历史，得逐日累积），收盘后走日线聚合（1/3/5/10/20）。
 * 页面必须把这两件事分开写清楚，否则用户看到 +4.65% 却标着「收盘」会以为
 * 数据坏了。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '@/api'
import type { HotLines, HotSector, HotspotData, SectorStock } from '@/types'
import { fmtAmount, fmtDate, fmtPct, toneOf } from '@/utils/format'

const WINDOWS = [1, 3, 5, 10, 20]
const router = useRouter()
const data = ref<HotspotData | null>(null)
const lines = ref<HotLines | null>(null)
const loading = ref(true)
const linesLoading = ref(true)
const window = ref(5)
// 默认看题材。行业只有 128 个二级分类，粒度粗到看不出「炒什么」——用户
// 打开这一页想知道的是「固态电池还是算力」，那只有概念板块答得上来。
// 行业视角留在页签里，需要看权重轮动时再切。
const scope = ref<'all' | 'industry' | 'concept'>('concept')

let timer: number | undefined

async function load() {
  // 遮罩只在首屏给。后台每 15s 刷新一次，每次都盖一层 v-loading 会让整块
  // 面板反复闪白，鼠标停在上面时看起来就像页面卡死了。
  if (!data.value) loading.value = true
  try {
    data.value = await api.hotspot(window.value, 15)
  } finally {
    loading.value = false
  }
}

async function loadLines() {
  if (!lines.value) linesLoading.value = true
  try {
    lines.value = await api.hotlines(10)
  } finally {
    linesLoading.value = false
  }
}

function pick(w: number) {
  if (window.value === w) return
  window.value = w
  load()
}

/** 盘中 15s 一轮：板块榜是自算的，打的是本地网格，不需要节流上游 */
function schedule() {
  if (timer) globalThis.clearTimeout(timer)
  const ms = data.value?.live ? 15_000 : 300_000
  timer = globalThis.setTimeout(async () => {
    if (document.visibilityState === 'visible') {
      // 单轮失败不能把定时器链打断：一次超时之后页面就再也不刷新了，
      // 表现是「数据停在那儿不动」，比报个错严重得多。
      try {
        await load()
        await loadLines()
      } catch {
        /* 下一轮接着来 */
      }
    }
    schedule()
  }, ms)
}

const rows = computed<HotSector[]>(() => {
  if (!data.value) return []
  if (scope.value === 'industry') return data.value.industry
  if (scope.value === 'concept') return data.value.concept
  return data.value.sectors
})

/** 主线取的是「今天」，板块榜取的是库里最新交易日——盘中两者会差一天，必须标出来 */
const linesLabel = computed(() => {
  const l = lines.value
  if (!l?.date) return ''
  const head = `涨停原因聚类 · ${l.date} ${data.value?.live ? '盘中' : '收盘'}`
  // 这里数的是同花顺涨停池，和上面宽度条自算的涨停家数不是同一口径，
  // 写「全市场」会让人以为是同一份名单在自相矛盾。
  return l.total ? `${head} · ${l.total} 家已归因` : head
})

/** 概念板块刚建库时只有一个快照，多窗口涨幅全是 null，要明说而不是显示 0 */
const conceptHint = computed(() => {
  if (data.value?.live) return ''
  const d = data.value?.concept_days ?? 0
  if (d <= 0) return '概念板块还没同步，先跑一次同步'
  if (d < 3) return `概念板块只攒了 ${d} 天快照，多窗口涨幅会逐步出现`
  return ''
})

/** 板块榜标题右下角那句：盘中给快照时间，收盘给交易日 */
const boardLabel = computed(() => {
  const d = data.value
  if (!d?.trade_date) return ''
  return d.live ? `盘中实时 ${d.as_of || ''}` : `${d.trade_date} 收盘`
})

const breadth = computed(() => data.value?.breadth)

/*
 * 左栏点板块 → 右栏换成它的成分股。
 *
 * 右栏默认展示全市场龙头，所以「选中」是个可以取消的状态（再点一次同一行
 * 或点「返回」），不是一个跳转。请求带序号：连点两个板块时，先发的那个
 * 晚回来会盖掉后选的，序号守住最后一次。
 */
const picked = ref<HotSector | null>(null)
const stocks = ref<SectorStock[]>([])
const stockTotal = ref(0)
const stockDate = ref('')
const stocksLoading = ref(false)
let pickSeq = 0

async function pickSector(r: HotSector) {
  if (picked.value?.code === r.code) {
    clearPick()
    return
  }
  const seq = ++pickSeq
  picked.value = r
  stocks.value = []
  stocksLoading.value = true
  try {
    const res = await api.sectorStocks(r.kind, r.code, 20)
    if (seq !== pickSeq) return
    stocks.value = res.items
    stockTotal.value = res.total
    stockDate.value = res.date ?? ''
  } finally {
    if (seq === pickSeq) stocksLoading.value = false
  }
  // 小屏上两栏叠成一列，右栏在下方，不滚过去等于点了没反应
  document.querySelector('.pick-panel')?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
}

function clearPick() {
  pickSeq += 1
  picked.value = null
  stocks.value = []
  stockTotal.value = 0
  stockDate.value = ''
  stocksLoading.value = false
}

// 切「全部/行业/题材」时左栏整体换了一批，留着旧选中会高亮不到任何行
watch(scope, clearPick)

/** 成分股点一下直接进行情页看 K 线——看到名字想去翻图是这里最常发生的动作 */
function openStock(code: string) {
  router.push({ name: 'market', query: { code } })
}

/** 相位决定颜色：进攻用暖色，退潮用绿色（A 股跌色），震荡用灰 */
const PHASE_TONE: Record<string, string> = {
  启动: 'phase-start',
  加速: 'phase-up',
  高潮: 'phase-hot',
  退潮: 'phase-down',
  震荡: 'phase-flat',
}

function phaseClass(phase: string | null | undefined): string {
  return PHASE_TONE[phase || '震荡'] || 'phase-flat'
}

/** 热度条宽度：60 分以下基本是陪跑，压到 12% 起步才看得见差异 */
function heatWidth(heat: number): string {
  return `${Math.max(6, Math.min(100, heat))}%`
}

/**
 * 每一行为什么排这个位置。
 *
 * 必须解释清楚，因为排序**故意不只看涨幅**：银行 5 日涨 2.95% 却排在
 * 涨 -0.63% 的铁路公路后面，用户第一反应是「算错了」。实际原因是银行
 * 42 只成分股只有 12 只在涨——少数权重股拉指数，不是板块行情。
 * hover 给出拆解，比在表格里再加三列更省地方。
 */
function explain(r: HotSector): string {
  const parts = [
    `${r.name}（${r.kind === 'concept' ? '题材' : '行业'}）`,
    `近 ${data.value?.window ?? 5} 日 ${fmtPct(r.window_pct)}`,
  ]
  if (r.rel_pct !== null && r.rel_pct !== undefined) {
    parts.push(`跑赢同类 ${r.rel_pct > 0 ? '+' : ''}${r.rel_pct.toFixed(2)}%`)
  }
  parts.push(`红盘 ${r.adv_ratio}%（${r.up}/${r.count}）`)
  if (r.limit_up) parts.push(`涨停 ${r.limit_up} 家`)
  if (r.streak) parts.push(`连涨 ${r.streak} 天`)
  if (r.phase) parts.push(`相位 ${r.phase}`)
  parts.push(`热度 ${r.heat.toFixed(0)}`)
  return parts.join(' · ')
}

onMounted(async () => {
  await loadLines()
  await load()
  schedule()
})
onBeforeUnmount(() => {
  if (timer) globalThis.clearTimeout(timer)
})
</script>

<template>
  <div class="page">
    <template v-if="data && data.trade_date">
      <!-- 市场状态 + 窗口切换 -->
      <section class="panel" v-loading="loading" element-loading-text="正在算热点…">
        <div class="panel-head">
          <div class="panel-title">
            市场热点
            <span class="panel-sub">{{ boardLabel }}</span>
          </div>
          <!-- 盘中多窗口同样可用：板块级历史是空的，但个股日线齐全，
               窗口涨幅用「实时价 / N 个交易日前收盘价」逐票算再按市值加权 -->
          <div class="seg" role="tablist">
            <button
              v-for="w in WINDOWS"
              :key="w"
              class="seg-btn"
              :class="{ on: window === w }"
              role="tab"
              :aria-selected="window === w"
              @click="pick(w)"
            >
              {{ w }}日
            </button>
          </div>
        </div>
        <div v-if="breadth" class="stats">
          <div class="stat">
            <div class="stat-k">上涨</div>
            <div class="stat-v up">{{ breadth.up ?? '—' }}</div>
          </div>
          <div class="stat">
            <div class="stat-k">下跌</div>
            <div class="stat-v down">{{ breadth.down ?? '—' }}</div>
          </div>
          <div class="stat">
            <div class="stat-k">涨停</div>
            <!-- 固定用本地全市场判定，不用涨停池的家数：涨停池不含北交所，
                 上游通的时候是 41、不通的时候退回本地是 49，数字会跟着上游
                 状态跳。总览页显示的也是本地口径，两处必须一致。 -->
            <div class="stat-v up">{{ breadth.limit_up ?? '—' }}</div>
          </div>
          <div class="stat">
            <div class="stat-k">跌停</div>
            <div class="stat-v down">{{ breadth.limit_down ?? '—' }}</div>
          </div>
          <div class="stat">
            <div class="stat-k">炸板率</div>
            <!-- 本地兜底拿不到炸板数据，此时必须显示「—」而不是 0%：
                 0% 的含义是「没有一只炸板」，和「不知道」完全是两回事。 -->
            <div
              class="stat-v"
              :class="!data.leaders.local && data.leaders.broken_rate > 30 ? 'down' : ''"
            >
              {{ data.leaders.available && !data.leaders.local ? `${data.leaders.broken_rate}%` : '—' }}
            </div>
          </div>
          <div class="stat">
            <div class="stat-k">最高板</div>
            <div class="stat-v">{{ data.leaders.max_boards || '—' }}</div>
          </div>
          <div class="stat">
            <div class="stat-k">成交额</div>
            <div class="stat-v">{{ fmtAmount(breadth.amount) }}</div>
          </div>
        </div>
      </section>
    </template>

    <!-- 今日主线：炒什么、为什么、谁在带头 -->
    <section class="panel section-gap" v-loading="linesLoading" element-loading-text="正在取涨停原因…">
      <div class="panel-head">
        <div class="panel-title">
          今日主线
          <span class="panel-sub">{{ linesLabel || '涨停原因聚类' }}</span>
        </div>
      </div>
      <div v-if="lines && lines.items.length" class="lines">
        <article v-for="l in lines.items" :key="l.name" class="line">
          <header class="line-top">
            <span class="line-name">{{ l.name }}</span>
            <span class="line-count">{{ l.count }}<em>家</em></span>
          </header>
          <div class="line-meta">
            <span>最高 {{ l.high || l.boards + '板' }}</span>
            <span v-if="l.continuous">连板 {{ l.continuous }} 家</span>
          </div>
          <ul v-if="l.reasons.length" class="why">
            <li v-for="(r, i) in l.reasons" :key="i" :title="r">{{ r }}</li>
          </ul>
          <div v-if="l.leaders.length" class="leads">
            <div v-for="x in l.leaders" :key="x.code" class="lead">
              <span class="lead-boards" :class="{ hot: x.boards >= 3 }">{{ x.boards }}板</span>
              <span class="lead-name">{{ x.name }}</span>
              <span class="lead-why" :title="x.reason">{{ x.reason || '—' }}</span>
            </div>
          </div>
        </article>
      </div>
      <p v-else-if="!linesLoading" class="empty">
        原因数据取不到，可能是数据源限频，稍后再看
      </p>
    </section>

    <template v-if="data && data.trade_date">
      <!-- 板块榜 + 龙头 -->
      <div class="cols section-gap">
        <section class="panel">
          <div class="panel-head">
            <div class="panel-title">
              板块强度
            </div>
            <div class="seg" role="tablist">
              <button
                v-for="s in [{ k: 'all', t: '全部' }, { k: 'industry', t: '行业' }, { k: 'concept', t: '题材' }]"
                :key="s.k"
                class="seg-btn"
                :class="{ on: scope === s.k }"
                @click="scope = s.k as 'all' | 'industry' | 'concept'"
              >
                {{ s.t }}
              </button>
            </div>
          </div>

          <p v-if="conceptHint && scope !== 'industry'" class="hint">{{ conceptHint }}</p>

          <div class="board">
            <div class="board-head">
              <span>#</span>
              <span>板块</span>
              <span class="ta-r">{{ window }}日</span>
              <span class="ta-r">超额</span>
              <span class="ta-r">红盘</span>
              <span>相位</span>
              <span>热度</span>
            </div>
            <div
              v-for="(r, i) in rows"
              :key="r.code"
              class="board-row"
              :class="{ on: picked?.code === r.code }"
              :title="explain(r)"
              @click="pickSector(r)"
            >
              <span class="rank">{{ i + 1 }}</span>
              <span class="name">
                {{ r.name }}
                <em
                  v-if="scope === 'all'"
                  class="badge"
                  :class="{ 'badge-dim': r.kind === 'industry' }"
                >{{ r.kind === 'concept' ? '题材' : '行业' }}</em>
              </span>
              <span class="ta-r num" :class="toneOf(r.window_pct)">{{ fmtPct(r.window_pct) }}</span>
              <!-- 超额单独成列：普跌日里「跌 3.6% 但跑赢 3.2%」才是信息，
                   只给绝对涨幅用户会以为排序坏了 -->
              <span class="ta-r num" :class="toneOf(r.rel_pct)">
                {{ r.rel_pct === null || r.rel_pct === undefined ? '—' : (r.rel_pct > 0 ? '+' : '') + r.rel_pct.toFixed(1) }}
              </span>
              <span class="ta-r num dim">{{ r.adv_ratio.toFixed(0) }}%</span>
              <span class="phase" :class="phaseClass(r.phase)">{{ r.phase || '—' }}</span>
              <span class="heat">
                <i :style="{ width: heatWidth(r.heat) }"></i>
                <b>{{ r.heat.toFixed(0) }}</b>
              </span>
            </div>
            <p v-if="!rows.length" class="empty">这个范围下没有数据</p>
          </div>
        </section>

        <section class="panel pick-panel">
          <div class="panel-head">
            <div class="panel-title">
              {{ picked ? picked.name : '龙头' }}
              <span class="panel-sub">
                <template v-if="picked">
                  {{ stockTotal }} 只<template v-if="stockDate"> · {{ data?.live ? '实时' : fmtDate(stockDate) + ' 收盘' }}</template>
                </template>
                <template v-else>
                  {{ data.leaders.local ? '上游限频，按日线回溯连板' : '按连板、封单、首封时间打分' }}
                </template>
              </span>
            </div>
            <button v-if="picked" class="link-btn" @click="clearPick">返回</button>
          </div>

          <div v-if="picked" class="stocks" v-loading="stocksLoading">
            <div class="stock-head">
              <span>#</span>
              <span>名称</span>
              <span class="ta-r">涨幅</span>
              <span class="ta-r">成交额</span>
            </div>
            <div
              v-for="(s, i) in stocks"
              :key="s.code"
              class="stock-row"
              title="打开 K 线"
              @click="openStock(s.code)"
            >
              <span class="rank">{{ i + 1 }}</span>
              <span class="name">
                {{ s.name }}<em v-if="s.limit_up" class="lu">涨停</em>
              </span>
              <span class="ta-r num" :class="toneOf(s.change_pct)">{{ fmtPct(s.change_pct) }}</span>
              <span class="ta-r num dim">{{ fmtAmount(s.amount * 1e8) }}</span>
            </div>
            <p v-if="stocks.length && stockTotal > stocks.length" class="more">
              共 {{ stockTotal }} 只，按涨幅显示前 {{ stocks.length }} 只
            </p>
            <p v-if="!stocks.length && !stocksLoading" class="empty">
              这个板块取不到成分股行情
            </p>
          </div>

          <div v-else-if="data.leaders.available" class="leaders">
            <article v-for="l in data.leaders.top.slice(0, 8)" :key="l.code" class="leader">
              <div class="leader-top">
                <span class="boards" :class="{ hot: l.boards >= 3 }">{{ l.boards }}板</span>
                <span class="leader-name">{{ l.name }}</span>
                <span class="leader-pct" :class="toneOf(l.change_pct)">{{ fmtPct(l.change_pct) }}</span>
              </div>
              <div class="leader-meta">
                <span>{{ l.industry || '—' }}</span>
                <span v-if="l.seal_fund">封单 {{ fmtAmount(l.seal_fund) }}</span>
                <span v-if="l.broken" class="warn">炸 {{ l.broken }} 次</span>
                <span v-else-if="l.first_seal">首封 {{ l.first_seal.slice(0, 5) }}</span>
                <span v-else>{{ fmtAmount(l.amount) }}</span>
              </div>
            </article>
          </div>
          <p v-else class="empty">涨停板池取不到，可能是数据源限频，稍后再看</p>
        </section>
      </div>
    </template>
    <p v-else-if="!loading" class="empty">没有数据，先同步行情</p>
  </div>
</template>

<style scoped>
/*
 * 高度由 MarketShell 的 `.body > * { flex: 1; min-height: 0 }` 锁定，而
 * `.body` 本身是 overflow:hidden——所以页面**必须自己滚**，否则「今日主线 +
 * 板块强度 + 龙头」三块内容一超屏就被裁掉，鼠标滚轮完全没反应（实测 1440
 * 高 900 时裁掉 562px）。这与项目「分区独立滚动」的约定一致。
 */
.page {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding-right: 2px;
}
.section-gap {
  margin-top: 16px;
}

/* ---------------------------------------------------------------- 页签 */
.seg {
  display: inline-flex;
  padding: 2px;
  gap: 2px;
  border-radius: 7px;
  background: var(--af-surface-3);
}
.seg-btn {
  min-width: 44px;
  height: 24px;
  padding: 0 10px;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--af-ink-3);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.14s ease, color 0.14s ease;
}
.seg-btn:hover {
  color: var(--af-ink);
}
.seg-btn.on {
  background: var(--af-ink);
  color: #fff;
}

/* ---------------------------------------------------------------- 状态条 */
.stats {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 28px;
  padding: 12px 16px;
  border-top: 1px solid var(--af-border);
}
.stat-k {
  color: var(--af-ink-3);
  font-size: 11px;
  margin-bottom: 2px;
}
.stat-v {
  font-size: 16px;
  font-weight: 500;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

/* ---------------------------------------------------------------- 主线 */
/*
 * 一块板块一张卡，卡片内部三段：谁（名 + 涨幅 + 家数）→ 为什么（催化）
 * → 谁在带头（3 只龙头）。不用「热度条」这种抽象刻度，这块的信息量在
 * 文字里，不在数值大小上。
 */
.lines {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(292px, 1fr));
  gap: 10px;
  padding: 14px 16px;
  border-top: 1px solid var(--af-border);
}
.line {
  padding: 11px 12px;
  border: 1px solid var(--af-border);
  border-radius: var(--af-radius-sm);
  background: var(--af-surface-2);
}
.line-top {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
}
.line-name {
  font-size: 14px;
  font-weight: 600;
  color: var(--af-ink);
}
.line-count {
  font-size: 15px;
  font-weight: 600;
  color: var(--af-ink);
  font-variant-numeric: tabular-nums;
}
.line-count em {
  margin-left: 2px;
  font-size: 11px;
  font-weight: 400;
  font-style: normal;
  color: var(--af-ink-3);
}
.line-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 10px;
  margin-top: 3px;
  color: var(--af-ink-3);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}

/* 催化文案是整块卡片的主体：限两行，全文放 title。
   行数放开会让相邻卡片高度差到两倍，网格对不齐。 */
.why {
  margin: 8px 0 0;
  padding: 0;
  list-style: none;
  color: var(--af-ink-2);
  font-size: 11.5px;
  line-height: 1.55;
}
.why li {
  position: relative;
  padding-left: 9px;
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow: hidden;
}
.why li + li {
  margin-top: 3px;
}
.why li::before {
  content: "";
  position: absolute;
  left: 0;
  top: 7px;
  width: 3px;
  height: 3px;
  border-radius: 50%;
  background: var(--af-ink-4);
}

.leads {
  margin-top: 9px;
  padding-top: 8px;
  border-top: 1px dashed var(--af-border);
}
.lead {
  display: flex;
  align-items: baseline;
  gap: 6px;
  min-width: 0;
}
.lead + .lead {
  margin-top: 4px;
}
.lead-boards {
  flex: none;
  min-width: 26px;
  padding: 0 4px;
  border-radius: 3px;
  background: var(--af-surface-3);
  color: var(--af-ink-2);
  font-size: 10.5px;
  font-weight: 600;
  line-height: 15px;
  text-align: center;
  font-variant-numeric: tabular-nums;
}
.lead-boards.hot {
  background: var(--af-up-soft);
  color: var(--af-up);
}
.lead-name {
  flex: none;
  font-size: 12.5px;
  color: var(--af-ink);
}
.lead-why {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--af-ink-3);
  font-size: 11px;
}

/* ---------------------------------------------------------------- 两栏 */
.cols {
  display: grid;
  grid-template-columns: minmax(0, 1.55fr) minmax(260px, 1fr);
  gap: 16px;
  align-items: start;
}
@media (max-width: 1080px) {
  .cols {
    grid-template-columns: minmax(0, 1fr);
  }
}

/* 小屏放不下 7 列，把「红盘」去掉。它是热度的构成项之一，但拆解在
   tooltip 里还看得到，而涨幅、超额、相位这三项是这张表的主要信息。 */
@media (max-width: 560px) {
  .board-head,
  .board-row {
    grid-template-columns: 22px minmax(66px, 1.4fr) 50px 42px 42px 56px;
    gap: 6px;
    padding: 0 12px;
  }
  .board-head > :nth-child(5),
  .board-row > :nth-child(5) {
    display: none;
  }
}

/* ---------------------------------------------------------------- 板块榜 */
.board {
  border-top: 1px solid var(--af-border);
}
.board-head,
.board-row {
  display: grid;
  grid-template-columns: 26px minmax(96px, 1.4fr) 58px 50px 44px 46px 72px;
  align-items: center;
  gap: 8px;
  padding: 0 16px;
}
.board-head {
  height: 30px;
  color: var(--af-ink-3);
  font-size: 11px;
  border-bottom: 1px solid var(--af-border);
}
.board-row {
  height: 34px;
  font-size: 12.5px;
  border-bottom: 1px solid var(--af-border);
  cursor: pointer;
}
.board-row:last-child {
  border-bottom: 0;
}
.board-row:hover {
  background: var(--af-surface-2);
}
/* 选中行：左侧竖条 + 底色。只变背景不够，一屏十几行里看不出焦点在哪 */
.board-row.on {
  background: var(--af-brand-soft);
  box-shadow: inset 2px 0 0 var(--af-brand);
}
.board-row.on .name {
  color: var(--af-brand);
}
.rank {
  color: var(--af-ink-4);
  font-variant-numeric: tabular-nums;
}
.name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--af-ink);
}
.badge {
  margin-left: 5px;
  padding: 0 4px;
  border-radius: 3px;
  background: var(--af-brand-soft);
  color: var(--af-brand);
  font-size: 10px;
  font-style: normal;
  vertical-align: 1px;
}
.badge-dim {
  background: var(--af-surface-3);
  color: var(--af-ink-3);
}
.num {
  font-variant-numeric: tabular-nums;
  text-align: right;
}
.dim {
  color: var(--af-ink-3);
}
.ta-r {
  text-align: right;
}

.phase {
  font-size: 11px;
  padding: 1px 0;
  text-align: center;
  border-radius: 3px;
  background: var(--af-surface-3);
  color: var(--af-ink-3);
}
.phase-start {
  background: var(--af-brand-soft);
  color: var(--af-brand);
}
.phase-up {
  background: var(--af-up-soft);
  color: var(--af-up);
}
.phase-hot {
  background: var(--af-warn-soft);
  color: var(--af-warn);
}
.phase-down {
  background: var(--af-down-soft);
  color: var(--af-down);
}

.heat {
  position: relative;
  height: 14px;
  border-radius: 3px;
  background: var(--af-surface-3);
  overflow: hidden;
}
.heat i {
  position: absolute;
  inset: 0 auto 0 0;
  background: linear-gradient(90deg, var(--af-ink-5), var(--af-ink-4));
  border-radius: 3px;
}
/* 数字浮在填充条上，填充只能用浅灰：条越长越深就会把读数吃掉 */
.heat b {
  position: absolute;
  inset: 0 4px 0 auto;
  display: grid;
  place-items: center;
  font-size: 10px;
  font-weight: 600;
  color: var(--af-ink);
  font-variant-numeric: tabular-nums;
}

/* ---------------------------------------------------------------- 成分股 */
.link-btn {
  padding: 0 2px;
  border: 0;
  background: none;
  color: var(--af-brand);
  font-size: 12px;
  cursor: pointer;
}
.link-btn:hover {
  text-decoration: underline;
}
/* 加载时列表是空的，不给最小高度面板会塌成一条线，点一下像整块消失了 */
.stocks {
  min-height: 220px;
  border-top: 1px solid var(--af-border);
}
.stock-head,
.stock-row {
  display: grid;
  grid-template-columns: 24px minmax(0, 1fr) 56px 68px;
  align-items: center;
  gap: 8px;
  padding: 0 16px;
}
.stock-head {
  height: 28px;
  border-bottom: 1px solid var(--af-border);
  color: var(--af-ink-3);
  font-size: 11px;
}
.stock-row {
  height: 32px;
  border-bottom: 1px solid var(--af-border);
  font-size: 12.5px;
  cursor: pointer;
}
.stock-row:last-child {
  border-bottom: 0;
}
.stock-row:hover {
  background: var(--af-surface-2);
}
.more {
  margin: 0;
  padding: 8px 16px;
  color: var(--af-ink-4);
  font-size: 11px;
  text-align: center;
}
.lu {
  margin-left: 5px;
  padding: 0 4px;
  border-radius: 3px;
  background: var(--af-up-soft);
  color: var(--af-up);
  font-size: 10px;
  font-style: normal;
}

/* ---------------------------------------------------------------- 龙头 */
.leaders {
  display: flex;
  flex-direction: column;
  gap: 1px;
  border-top: 1px solid var(--af-border);
  background: var(--af-border);
}
.leader {
  padding: 9px 16px;
  background: var(--af-surface);
}
.leader-top {
  display: flex;
  align-items: center;
  gap: 8px;
}
.boards {
  flex: none;
  min-width: 30px;
  height: 18px;
  padding: 0 5px;
  border-radius: 4px;
  background: var(--af-surface-3);
  color: var(--af-ink-2);
  font-size: 11px;
  font-weight: 600;
  line-height: 18px;
  text-align: center;
}
.boards.hot {
  background: var(--af-up-soft);
  color: var(--af-up);
}
.leader-name {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13px;
  color: var(--af-ink);
}
.leader-pct {
  font-size: 12.5px;
  font-variant-numeric: tabular-nums;
}
.leader-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 3px;
  padding-left: 38px;
  color: var(--af-ink-3);
  font-size: 11px;
}
.warn {
  color: var(--af-warn);
}

.empty {
  padding: 24px 16px;
  color: var(--af-ink-4);
  font-size: 12.5px;
  text-align: center;
}
.hint {
  margin: 0;
  padding: 8px 16px;
  border-top: 1px solid var(--af-border);
  background: var(--af-warn-soft);
  color: var(--af-warn);
  font-size: 12px;
}
</style>
