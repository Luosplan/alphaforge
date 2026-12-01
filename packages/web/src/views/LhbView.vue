<script setup lang="ts">
/**
 * 龙虎榜：大资金当日买了什么、流进哪些板块、席位是谁。
 *
 * 三块按「总 → 板块 → 个股」排：顶部净流向摘要 → 左栏板块净流入 →
 * 右栏上榜个股。点个股右侧抽屉看买卖席位；命中名录的营业部标成游资机柜，
 * 也可在席位上手工标记（写入 data/lhb-traders.json）。
 *
 * 金额全是亿元。同一只票多原因上榜时，板块汇总只计 |净额| 最大那条，
 * 个股列表仍按原因分行，与交易所披露一致。
 */
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '@/api'
import { useAppStore } from '@/stores/app'
import type { LhbData, LhbSeat, LhbSector, LhbStock, LhbStockDetail } from '@/types'
import { fmtDate, fmtPct, toneOf } from '@/utils/format'

const router = useRouter()
const store = useAppStore()
const data = ref<LhbData | null>(null)
const loading = ref(true)
const date = ref<string | undefined>(undefined)

const pickedSector = ref<string | null>(null)
const onlyHot = ref(false)
const picked = ref<LhbStock | null>(null)
const detail = ref<LhbStockDetail | null>(null)
const detailLoading = ref(false)
let detailSeq = 0

const drawerOpen = computed({
  get: () => !!picked.value,
  set: (open: boolean) => {
    if (!open) {
      picked.value = null
      detail.value = null
    }
  },
})

async function load(d?: string) {
  loading.value = true
  picked.value = null
  detail.value = null
  try {
    data.value = await api.lhb(d)
    date.value = data.value.date ?? undefined
  } finally {
    loading.value = false
  }
}

function pickDate(d: string) {
  if (d === date.value) return
  load(d)
}

const summary = computed(() => data.value?.summary)
const sectors = computed(() => data.value?.sectors ?? [])

const stocks = computed(() => {
  let all = data.value?.stocks ?? []
  if (pickedSector.value) all = all.filter((s) => s.industry === pickedSector.value)
  if (onlyHot.value) all = all.filter((s) => (s.traders?.length || 0) > 0)
  return all
})

const maxSectorAbs = computed(() => {
  const vals = sectors.value.map((s) => Math.abs(s.net_amt))
  return Math.max(...vals, 0.01)
})

function sectorWidth(s: LhbSector): string {
  return `${Math.max(4, Math.min(100, (Math.abs(s.net_amt) / maxSectorAbs.value) * 100))}%`
}

function pickSector(name: string) {
  pickedSector.value = pickedSector.value === name ? null : name
}

async function pickStock(s: LhbStock) {
  if (picked.value?.code === s.code && picked.value?.reason === s.reason) {
    drawerOpen.value = false
    return
  }
  const seq = ++detailSeq
  picked.value = s
  detail.value = null
  detailLoading.value = true
  try {
    const res = await api.lhbStock(s.code, date.value)
    if (seq !== detailSeq) return
    detail.value = res
  } finally {
    if (seq === detailSeq) detailLoading.value = false
  }
}

function openMarket(code: string) {
  router.push({ name: 'market', query: { code } })
}

function signed(n: number | null | undefined): string {
  if (typeof n !== 'number' || !Number.isFinite(n)) return '—'
  return `${n > 0 ? '+' : ''}${n.toFixed(2)}`
}

function seatLabel(s: LhbSeat): string {
  return s.trader || s.seat_type
}

function seatTagClass(s: LhbSeat): string {
  return s.trader ? '游资' : s.seat_type
}

function seatShort(s: LhbSeat | null | undefined): string {
  if (!s) return '—'
  if (s.trader) return s.trader
  const name = s.seat_name || ''
  if (name.length <= 14) return name
  return name.slice(-14)
}

const seatCompare = computed(() => {
  const buy = detail.value?.buy ?? []
  const sell = detail.value?.sell ?? []
  const buyTotal = buy.reduce((n, s) => n + (s.buy_amt || 0), 0)
  const sellTotal = sell.reduce((n, s) => n + (s.sell_amt || 0), 0)
  const net = buyTotal - sellTotal
  const sum = Math.max(buyTotal + sellTotal, 0.01)
  const rows = Math.max(buy.length, sell.length, 0)
  const maxAmt = Math.max(
    ...buy.map((s) => s.buy_amt || 0),
    ...sell.map((s) => s.sell_amt || 0),
    0.01,
  )
  const pairs = Array.from({ length: rows }, (_, i) => ({
    buy: buy[i] ?? null,
    sell: sell[i] ?? null,
  }))
  return {
    buyTotal,
    sellTotal,
    net,
    buyPct: (buyTotal / sum) * 100,
    sellPct: (sellTotal / sum) * 100,
    maxAmt,
    pairs,
  }
})

function cmpWidth(amt: number | null | undefined): string {
  const n = typeof amt === 'number' && Number.isFinite(amt) ? Math.abs(amt) : 0
  return `${Math.max(n > 0 ? 4 : 0, Math.min(100, (n / seatCompare.value.maxAmt) * 100))}%`
}

async function markSeat(s: LhbSeat) {
  let value = ''
  try {
    ;({ value } = await ElMessageBox.prompt(
      `席位：${s.seat_name}`,
      s.trader ? '修改机柜标记' : '标记知名机柜',
      {
        confirmButtonText: '保存',
        cancelButtonText: '取消',
        inputValue: s.trader || '',
        inputPlaceholder: '如：陈小群 / 赵老哥；留空则取消自定义标记',
      },
    ))
  } catch {
    return
  }
  const name = (value || '').trim()
  await api.lhbMarkTrader(s.seat_name, name)
  ElMessage.success(name ? `已标记为 ${name}` : '已取消自定义标记')
  if (picked.value) {
    detail.value = await api.lhbStock(picked.value.code, date.value)
  }
  data.value = await api.lhb(date.value)
}

onMounted(() => load())
watch([pickedSector, onlyHot], () => {
  picked.value = null
  detail.value = null
})
</script>

<template>
  <div class="page" v-loading="loading" element-loading-text="正在取龙虎榜…">
    <section class="panel">
      <div class="panel-head">
        <div class="panel-title">
          龙虎榜
          <span class="panel-sub" v-if="data?.date">{{ data.date }} 收盘</span>
        </div>
        <div v-if="data?.dates?.length" class="dates">
          <button
            v-for="d in data.dates.slice(0, 8)"
            :key="d"
            class="date-btn"
            :class="{ on: d === date }"
            @click="pickDate(d)"
          >
            {{ fmtDate(d) }}
          </button>
        </div>
      </div>

      <div v-if="summary && data?.available" class="stats">
        <div class="stat">
          <div class="stat-k">上榜</div>
          <div class="stat-v">{{ summary.count }}<em>只</em></div>
        </div>
        <div class="stat">
          <div class="stat-k">净买入</div>
          <div class="stat-v up">{{ signed(summary.net_buy) }}</div>
        </div>
        <div class="stat">
          <div class="stat-k">净卖出</div>
          <div class="stat-v down">{{ signed(summary.net_sell) }}</div>
        </div>
        <div class="stat">
          <div class="stat-k">合计净额</div>
          <div class="stat-v" :class="toneOf(summary.net_total)">{{ signed(summary.net_total) }}</div>
        </div>
        <div class="stat">
          <div class="stat-k">机构</div>
          <div class="stat-v" :class="toneOf(summary.inst_net)">{{ signed(summary.inst_net) }}</div>
        </div>
        <div class="stat">
          <div class="stat-k">北向</div>
          <div class="stat-v" :class="toneOf(summary.north_net)">{{ signed(summary.north_net) }}</div>
        </div>
        <div class="stat">
          <div class="stat-k">游资</div>
          <div class="stat-v" :class="toneOf(summary.hot_net)">{{ signed(summary.hot_net) }}</div>
        </div>
        <div class="stat">
          <div class="stat-k">营业部</div>
          <div class="stat-v" :class="toneOf(summary.dept_net)">{{ signed(summary.dept_net) }}</div>
        </div>
      </div>
      <p v-else-if="!loading" class="empty">
        {{ data?.date ? `${data.date} 暂无龙虎榜（盘中或休市）` : '还没有龙虎榜数据，先同步一次' }}
      </p>
      <p v-if="data?.available" class="hint">
        金额单位：亿元 · 点个股看买卖席位 · 席位可标记知名机柜（陈小群等）
      </p>
    </section>

    <template v-if="data?.available">
      <div class="cols">
        <section class="panel list-panel">
          <div class="panel-head">
            <div class="panel-title">
              流向板块
              <span class="panel-sub">{{ sectors.length }} 个行业</span>
            </div>
            <button v-if="pickedSector" class="link-btn" @click="pickedSector = null">全部</button>
          </div>
          <div class="board">
            <div class="board-head">
              <span>#</span>
              <span>行业</span>
              <span class="ta-r">净额</span>
              <span class="ta-r">家数</span>
              <span>流向</span>
            </div>
            <div class="board-body">
              <div
                v-for="(s, i) in sectors"
                :key="s.name"
                class="board-row"
                :class="{ on: pickedSector === s.name }"
                @click="pickSector(s.name)"
              >
                <span class="rank">{{ i + 1 }}</span>
                <span class="name">{{ s.name }}</span>
                <span class="ta-r num" :class="toneOf(s.net_amt)">{{ signed(s.net_amt) }}</span>
                <span class="ta-r num dim">{{ s.count }}</span>
                <span class="bar">
                  <i
                    :class="s.net_amt >= 0 ? 'pos' : 'neg'"
                    :style="{ width: sectorWidth(s) }"
                  />
                </span>
              </div>
              <p v-if="!sectors.length" class="empty">无板块数据</p>
            </div>
          </div>
        </section>

        <section class="panel list-panel">
          <div class="panel-head">
            <div class="panel-title">
              {{ pickedSector || '上榜个股' }}
              <span class="panel-sub">{{ stocks.length }} 条</span>
            </div>
            <button class="link-btn" :class="{ on: onlyHot }" @click="onlyHot = !onlyHot">
              {{ onlyHot ? '全部席位' : '只看游资' }}
            </button>
          </div>
          <div class="board stock-board">
            <div class="board-head stock-head">
              <span>#</span>
              <span>名称</span>
              <span class="ta-r">涨幅</span>
              <span class="ta-r">净买</span>
              <span>机柜 / 原因</span>
            </div>
            <div class="board-body">
              <div
                v-for="(s, i) in stocks"
                :key="`${s.code}-${s.reason}`"
                class="board-row stock-row"
                :class="{ on: picked?.code === s.code && picked?.reason === s.reason }"
                @click="pickStock(s)"
              >
                <span class="rank">{{ i + 1 }}</span>
                <span class="name">
                  <b>{{ s.name }}</b>
                  <em>{{ s.code }}</em>
                  <i v-if="!pickedSector" class="ind">{{ s.industry }}</i>
                </span>
                <span class="ta-r num" :class="toneOf(s.change_pct)">{{ fmtPct(s.change_pct) }}</span>
                <span class="ta-r num" :class="toneOf(s.net_amt)">{{ signed(s.net_amt) }}</span>
                <span class="meta">
                  <span v-if="s.traders?.length" class="trader-chips">
                    <em v-for="t in s.traders" :key="t" class="chip">{{ t }}</em>
                  </span>
                  <span class="reason" :title="s.reason">{{ s.reason || '—' }}</span>
                </span>
              </div>
              <p v-if="!stocks.length" class="empty">
                {{ onlyHot ? '当天没有命中名录的游资席位' : '这个板块下没有上榜股' }}
              </p>
            </div>
          </div>
        </section>
      </div>

      <el-drawer
        v-model="drawerOpen"
        :size="store.isMobile ? '100%' : 480"
        class="lhb-drawer"
        destroy-on-close
      >
        <template #header>
          <div class="drawer-head">
            <div class="dh-left">
              <span class="drawer-title">{{ detail?.name || picked?.name || '买卖席位' }}</span>
              <span class="drawer-sub num">{{ picked?.code }} · {{ date }}</span>
            </div>
            <button
              v-if="picked"
              class="link-btn"
              @click="openMarket(picked.code)"
            >
              行情
            </button>
          </div>
        </template>

        <div v-loading="detailLoading" class="drawer-body">
          <div v-if="detail?.listings?.length" class="listings">
            <div v-for="(l, i) in detail.listings" :key="i" class="listing">
              <span class="listing-reason">{{ l.reason }}</span>
              <span class="num" :class="toneOf(l.net_amt)">净 {{ signed(l.net_amt) }}</span>
              <span class="dim">买 {{ signed(l.buy_amt) }} / 卖 {{ signed(l.sell_amt) }}</span>
            </div>
          </div>

          <div v-if="detail && seatCompare.pairs.length" class="cmp">
            <div class="cmp-head">
              <span class="cmp-k">买卖对比</span>
              <span class="num" :class="toneOf(seatCompare.net)">净 {{ signed(seatCompare.net) }}</span>
            </div>
            <div class="cmp-totals">
              <div class="cmp-total up">
                <span class="k">买入合计</span>
                <span class="num">{{ signed(seatCompare.buyTotal) }}</span>
              </div>
              <div class="cmp-total down">
                <span class="k">卖出合计</span>
                <span class="num">{{ signed(seatCompare.sellTotal) }}</span>
              </div>
            </div>
            <div class="cmp-stack" :title="`买 ${seatCompare.buyPct.toFixed(0)}% / 卖 ${seatCompare.sellPct.toFixed(0)}%`">
              <i class="pos" :style="{ width: `${seatCompare.buyPct}%` }" />
              <i class="neg" :style="{ width: `${seatCompare.sellPct}%` }" />
            </div>
            <div class="cmp-cols">
              <span class="up">买入席位</span>
              <span class="down">卖出席位</span>
            </div>
            <div v-for="(p, i) in seatCompare.pairs" :key="i" class="cmp-row">
              <div class="cmp-side buy">
                <div class="cmp-meta">
                  <em v-if="p.buy" class="tag" :class="seatTagClass(p.buy)">{{ seatLabel(p.buy) }}</em>
                  <span class="cmp-name" :title="p.buy?.seat_name">{{ seatShort(p.buy) }}</span>
                  <span class="num up">{{ p.buy ? signed(p.buy.buy_amt) : '—' }}</span>
                </div>
                <span class="cmp-bar">
                  <i class="pos" :style="{ width: cmpWidth(p.buy?.buy_amt) }" />
                </span>
              </div>
              <div class="cmp-side sell">
                <div class="cmp-meta">
                  <em v-if="p.sell" class="tag" :class="seatTagClass(p.sell)">{{ seatLabel(p.sell) }}</em>
                  <span class="cmp-name" :title="p.sell?.seat_name">{{ seatShort(p.sell) }}</span>
                  <span class="num down">{{ p.sell ? signed(p.sell.sell_amt) : '—' }}</span>
                </div>
                <span class="cmp-bar">
                  <i class="neg" :style="{ width: cmpWidth(p.sell?.sell_amt) }" />
                </span>
              </div>
            </div>
          </div>

          <div class="seat-block">
            <div class="seat-title up">买入席位</div>
            <div v-for="(s, i) in detail?.buy || []" :key="`b-${i}`" class="seat-row">
              <span class="seat-rank">{{ i + 1 }}</span>
              <div class="seat-body">
                <div class="seat-top">
                  <em class="tag" :class="seatTagClass(s)">{{ seatLabel(s) }}</em>
                  <button class="mark-btn" title="标记机柜" @click.stop="markSeat(s)">标</button>
                </div>
                <div class="seat-name" :title="s.seat_name">{{ s.seat_name }}</div>
              </div>
              <div class="seat-amt">
                <span class="ta-r num up">{{ signed(s.buy_amt) }}</span>
                <span class="ta-r num dim tiny">净 {{ signed(s.net_amt) }}</span>
              </div>
            </div>
            <p v-if="detail && !detail.buy.length" class="empty">无买入席位</p>
          </div>

          <div class="seat-block">
            <div class="seat-title down">卖出席位</div>
            <div v-for="(s, i) in detail?.sell || []" :key="`s-${i}`" class="seat-row">
              <span class="seat-rank">{{ i + 1 }}</span>
              <div class="seat-body">
                <div class="seat-top">
                  <em class="tag" :class="seatTagClass(s)">{{ seatLabel(s) }}</em>
                  <button class="mark-btn" title="标记机柜" @click.stop="markSeat(s)">标</button>
                </div>
                <div class="seat-name" :title="s.seat_name">{{ s.seat_name }}</div>
              </div>
              <div class="seat-amt">
                <span class="ta-r num down">{{ signed(s.sell_amt) }}</span>
                <span class="ta-r num dim tiny">净 {{ signed(s.net_amt) }}</span>
              </div>
            </div>
            <p v-if="detail && !detail.sell.length" class="empty">无卖出席位</p>
          </div>
        </div>
      </el-drawer>
    </template>
  </div>
</template>

<style scoped>
.page {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 14px;
  overflow: hidden;
}
.page > .panel {
  flex-shrink: 0;
}

.stats {
  display: grid;
  grid-template-columns: repeat(8, minmax(0, 1fr));
  gap: 10px 12px;
  padding: 4px 4px 8px;
}
.stat-k {
  font-size: 11px;
  color: var(--af-ink-3);
}
.stat-v {
  margin-top: 2px;
  font-size: 16px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--af-ink);
}
.stat-v em {
  margin-left: 2px;
  font-size: 11px;
  font-weight: 400;
  font-style: normal;
  color: var(--af-ink-3);
}

.dates {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
.date-btn {
  border: 1px solid var(--af-border);
  background: transparent;
  color: var(--af-ink-2);
  border-radius: 4px;
  padding: 2px 8px;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  cursor: pointer;
}
.date-btn.on {
  border-color: var(--af-brand);
  color: var(--af-brand);
  background: var(--af-brand-soft, color-mix(in srgb, var(--af-brand) 12%, transparent));
}

.hint {
  margin: 0;
  padding: 0 4px 6px;
  font-size: 11px;
  color: var(--af-ink-3);
}

.cols {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.25fr);
  grid-template-rows: minmax(0, 1fr);
  gap: 14px;
  align-items: stretch;
}

.list-panel {
  display: flex;
  flex-direction: column;
  min-height: 0;
  overflow: hidden;
}

.board {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.board-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
}

.board-head,
.board-row {
  display: grid;
  grid-template-columns: 28px minmax(0, 1.2fr) 64px 40px minmax(56px, 1fr);
  gap: 6px;
  align-items: center;
  padding: 7px 8px;
  font-size: 12.5px;
}
.stock-head,
.stock-row {
  grid-template-columns: 28px minmax(0, 1.3fr) 56px 64px minmax(0, 1.6fr);
}
.board-head {
  flex-shrink: 0;
  color: var(--af-ink-3);
  font-size: 11px;
  border-bottom: 1px solid var(--af-border);
  background: var(--af-surface);
}
.board-row {
  cursor: pointer;
  border-radius: 6px;
}
.board-row:hover {
  background: var(--af-surface-2);
}
.board-row.on {
  background: var(--af-brand-soft, color-mix(in srgb, var(--af-brand) 10%, transparent));
}
.rank {
  color: var(--af-ink-3);
  font-variant-numeric: tabular-nums;
}
.name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--af-ink);
}
.name b {
  font-weight: 600;
}
.name em {
  margin-left: 6px;
  font-style: normal;
  font-size: 11px;
  color: var(--af-ink-3);
  font-variant-numeric: tabular-nums;
}
.name .ind {
  margin-left: 6px;
  font-style: normal;
  font-size: 10.5px;
  color: var(--af-ink-3);
  background: var(--af-surface-3);
  border-radius: 3px;
  padding: 0 4px;
}
.meta {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.trader-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 3px;
}
.chip {
  display: inline-block;
  padding: 0 5px;
  border-radius: 3px;
  font-size: 10.5px;
  font-style: normal;
  font-weight: 600;
  background: color-mix(in srgb, #c45c26 16%, transparent);
  color: #c45c26;
}
.reason {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--af-ink-3);
  font-size: 11.5px;
}
.ta-r { text-align: right; }
.dim { color: var(--af-ink-3); }
.num { font-variant-numeric: tabular-nums; }
.tiny { font-size: 10.5px; }

.bar {
  position: relative;
  height: 6px;
  border-radius: 3px;
  background: var(--af-surface-3);
  overflow: hidden;
}
.bar i {
  display: block;
  height: 100%;
  border-radius: 3px;
}
.bar i.pos { background: var(--af-up); }
.bar i.neg { background: var(--af-down); }

.link-btn {
  border: 0;
  background: transparent;
  color: var(--af-brand);
  font-size: 12.5px;
  cursor: pointer;
  padding: 2px 4px;
}
.link-btn.on {
  font-weight: 600;
}

.drawer-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  width: 100%;
  padding-right: 8px;
}
.dh-left {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.drawer-title {
  font-size: 16px;
  font-weight: 600;
  color: var(--af-ink);
}
.drawer-sub {
  font-size: 12px;
  color: var(--af-ink-3);
}
.drawer-body {
  min-height: 120px;
}

.listings {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 0 0 12px;
  border-bottom: 1px dashed var(--af-border);
  margin-bottom: 14px;
}
.listing {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 14px;
  align-items: baseline;
  font-size: 12.5px;
}
.listing-reason {
  color: var(--af-ink-2);
  flex: 1 1 180px;
  min-width: 0;
}

.cmp {
  margin-bottom: 18px;
  padding-bottom: 14px;
  border-bottom: 1px dashed var(--af-border);
}
.cmp-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
}
.cmp-k {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--af-ink);
}
.cmp-totals {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
  margin-bottom: 8px;
}
.cmp-total {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 8px 10px;
  border-radius: 6px;
  background: var(--af-surface-2);
}
.cmp-total .k {
  font-size: 11px;
  color: var(--af-ink-3);
}
.cmp-total .num {
  font-size: 15px;
  font-weight: 650;
}
.cmp-stack {
  display: flex;
  height: 8px;
  border-radius: 4px;
  overflow: hidden;
  background: var(--af-surface-3);
  margin-bottom: 12px;
}
.cmp-stack i {
  display: block;
  height: 100%;
}
.cmp-stack .pos { background: var(--af-up); }
.cmp-stack .neg { background: var(--af-down); }
.cmp-cols {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
  margin-bottom: 6px;
  font-size: 11px;
  font-weight: 600;
}
.cmp-row {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
  padding: 6px 0;
  border-bottom: 1px solid color-mix(in srgb, var(--af-border) 65%, transparent);
}
.cmp-side {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.cmp-meta {
  display: flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
}
.cmp-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 11.5px;
  color: var(--af-ink-2);
}
.cmp-meta .num {
  flex-shrink: 0;
  font-size: 11.5px;
  font-weight: 600;
}
.cmp-bar {
  display: block;
  height: 5px;
  border-radius: 3px;
  background: var(--af-surface-3);
  overflow: hidden;
}
.cmp-bar i {
  display: block;
  height: 100%;
  border-radius: 3px;
}
.cmp-bar .pos { background: var(--af-up); }
.cmp-bar .neg { background: var(--af-down); }

.seat-block + .seat-block {
  margin-top: 18px;
}
.seat-title {
  font-size: 12.5px;
  font-weight: 600;
  margin-bottom: 8px;
}
.seat-row {
  display: grid;
  grid-template-columns: 22px minmax(0, 1fr) 72px;
  gap: 6px;
  align-items: start;
  padding: 7px 0;
  font-size: 12px;
  border-bottom: 1px solid color-mix(in srgb, var(--af-border) 70%, transparent);
}
.seat-rank {
  color: var(--af-ink-3);
  font-variant-numeric: tabular-nums;
  padding-top: 2px;
}
.seat-body {
  min-width: 0;
}
.seat-top {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 2px;
}
.seat-name {
  color: var(--af-ink-2);
  line-height: 1.35;
  word-break: break-all;
  white-space: normal;
}
.seat-amt {
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.tag {
  display: inline-block;
  padding: 0 5px;
  border-radius: 3px;
  font-size: 10.5px;
  font-style: normal;
  font-weight: 600;
  background: var(--af-surface-3);
  color: var(--af-ink-3);
}
.tag.机构 {
  background: var(--af-up-soft);
  color: var(--af-up);
}
.tag.北向 {
  background: color-mix(in srgb, var(--af-brand) 14%, transparent);
  color: var(--af-brand);
}
.tag.游资 {
  background: color-mix(in srgb, #c45c26 16%, transparent);
  color: #c45c26;
}
.mark-btn {
  border: 1px solid var(--af-border);
  background: transparent;
  color: var(--af-ink-3);
  border-radius: 3px;
  font-size: 10px;
  padding: 0 4px;
  cursor: pointer;
  line-height: 1.5;
}
.mark-btn:hover {
  color: var(--af-brand);
  border-color: var(--af-brand);
}

.empty {
  margin: 16px 8px;
  color: var(--af-ink-3);
  font-size: 13px;
}

@media (max-width: 960px) {
  .stats { grid-template-columns: repeat(4, minmax(0, 1fr)); }
  .cols {
    grid-template-columns: 1fr;
    grid-template-rows: minmax(0, 0.85fr) minmax(0, 1.15fr);
  }
}
@media (max-width: 560px) {
  .stats { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .board-head,
  .board-row {
    grid-template-columns: 22px minmax(0, 1fr) 56px 36px;
  }
  .board-head span:nth-child(5),
  .board-row span:nth-child(5) {
    display: none;
  }
  .stock-head,
  .stock-row {
    grid-template-columns: 22px minmax(0, 1fr) 52px 56px;
  }
}
</style>
