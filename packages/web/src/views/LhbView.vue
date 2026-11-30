<script setup lang="ts">
/**
 * 龙虎榜：大资金当日买了什么、流进哪些板块、席位是谁。
 *
 * 三块按「总 → 板块 → 个股」排：顶部净流向摘要 → 左栏板块净流入 →
 * 右栏上榜个股。点个股展开买卖席位（机构 / 北向 / 营业部）。
 *
 * 金额全是亿元。同一只票多原因上榜时，板块汇总只计 |净额| 最大那条，
 * 个股列表仍按原因分行，与交易所披露一致。
 */
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '@/api'
import type { LhbData, LhbSector, LhbStock, LhbStockDetail } from '@/types'
import { fmtDate, fmtPct, toneOf } from '@/utils/format'

const router = useRouter()
const data = ref<LhbData | null>(null)
const loading = ref(true)
const date = ref<string | undefined>(undefined)

const pickedSector = ref<string | null>(null)
const picked = ref<LhbStock | null>(null)
const detail = ref<LhbStockDetail | null>(null)
const detailLoading = ref(false)
let detailSeq = 0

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
  const all = data.value?.stocks ?? []
  if (!pickedSector.value) return all
  return all.filter((s) => s.industry === pickedSector.value)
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
    picked.value = null
    detail.value = null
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
  document.querySelector('.seat-panel')?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
}

function openMarket(code: string) {
  router.push({ name: 'market', query: { code } })
}

function signed(n: number | null | undefined): string {
  if (typeof n !== 'number' || !Number.isFinite(n)) return '—'
  return `${n > 0 ? '+' : ''}${n.toFixed(2)}`
}

onMounted(() => load())
watch(pickedSector, () => {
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
          <div class="stat-k">营业部</div>
          <div class="stat-v" :class="toneOf(summary.dept_net)">{{ signed(summary.dept_net) }}</div>
        </div>
      </div>
      <p v-else-if="!loading" class="empty">
        {{ data?.date ? `${data.date} 暂无龙虎榜（盘中或休市）` : '还没有龙虎榜数据，先同步一次' }}
      </p>
      <p v-if="data?.available" class="hint">金额单位：亿元 · 板块按行业汇总，同票多原因只计净额最大一条</p>
    </section>

    <template v-if="data?.available">
      <div class="cols section-gap">
        <section class="panel">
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
        </section>

        <section class="panel">
          <div class="panel-head">
            <div class="panel-title">
              {{ pickedSector || '上榜个股' }}
              <span class="panel-sub">{{ stocks.length }} 条</span>
            </div>
          </div>
          <div class="board stock-board">
            <div class="board-head stock-head">
              <span>#</span>
              <span>名称</span>
              <span class="ta-r">涨幅</span>
              <span class="ta-r">净买</span>
              <span>原因</span>
            </div>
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
              <span class="reason" :title="s.reason">{{ s.reason || '—' }}</span>
            </div>
            <p v-if="!stocks.length" class="empty">这个板块下没有上榜股</p>
          </div>
        </section>
      </div>

      <section v-if="picked" class="panel section-gap seat-panel" v-loading="detailLoading">
        <div class="panel-head">
          <div class="panel-title">
            {{ detail?.name || picked.name }}
            <span class="panel-sub">{{ picked.code }} · 买卖席位</span>
          </div>
          <div class="head-actions">
            <button class="link-btn" @click="openMarket(picked.code)">行情</button>
            <button class="link-btn" @click="picked = null; detail = null">收起</button>
          </div>
        </div>

        <div v-if="detail?.listings?.length" class="listings">
          <div v-for="(l, i) in detail.listings" :key="i" class="listing">
            <span class="listing-reason">{{ l.reason }}</span>
            <span class="num" :class="toneOf(l.net_amt)">净 {{ signed(l.net_amt) }}</span>
            <span class="dim">买 {{ signed(l.buy_amt) }} / 卖 {{ signed(l.sell_amt) }}</span>
          </div>
        </div>

        <div class="seat-cols">
          <div>
            <div class="seat-title up">买入席位</div>
            <div v-for="(s, i) in detail?.buy || []" :key="`b-${i}`" class="seat-row">
              <span class="seat-rank">{{ i + 1 }}</span>
              <span class="seat-name" :title="s.seat_name">
                <em class="tag" :class="s.seat_type">{{ s.seat_type }}</em>
                {{ s.seat_name }}
              </span>
              <span class="ta-r num up">{{ signed(s.buy_amt) }}</span>
            </div>
            <p v-if="detail && !detail.buy.length" class="empty">无买入席位</p>
          </div>
          <div>
            <div class="seat-title down">卖出席位</div>
            <div v-for="(s, i) in detail?.sell || []" :key="`s-${i}`" class="seat-row">
              <span class="seat-rank">{{ i + 1 }}</span>
              <span class="seat-name" :title="s.seat_name">
                <em class="tag" :class="s.seat_type">{{ s.seat_type }}</em>
                {{ s.seat_name }}
              </span>
              <span class="ta-r num down">{{ signed(s.sell_amt) }}</span>
            </div>
            <p v-if="detail && !detail.sell.length" class="empty">无卖出席位</p>
          </div>
        </div>
      </section>
    </template>
  </div>
</template>

<style scoped>
.stats {
  display: grid;
  grid-template-columns: repeat(7, minmax(0, 1fr));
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
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.25fr);
  gap: 14px;
  align-items: start;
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
  grid-template-columns: 28px minmax(0, 1.3fr) 56px 64px minmax(0, 1.4fr);
}
.board-head {
  color: var(--af-ink-3);
  font-size: 11px;
  border-bottom: 1px solid var(--af-border);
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
.head-actions {
  display: flex;
  gap: 8px;
}

.listings {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 4px 8px 12px;
  border-bottom: 1px dashed var(--af-border);
  margin-bottom: 10px;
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

.seat-cols {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
  padding: 4px 4px 8px;
}
.seat-title {
  font-size: 12.5px;
  font-weight: 600;
  margin-bottom: 8px;
}
.seat-row {
  display: grid;
  grid-template-columns: 22px minmax(0, 1fr) 64px;
  gap: 6px;
  align-items: center;
  padding: 5px 0;
  font-size: 12px;
}
.seat-rank {
  color: var(--af-ink-3);
  font-variant-numeric: tabular-nums;
}
.seat-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--af-ink-2);
}
.tag {
  display: inline-block;
  margin-right: 4px;
  padding: 0 4px;
  border-radius: 3px;
  font-size: 10px;
  font-style: normal;
  font-weight: 500;
  background: var(--af-surface-3);
  color: var(--af-ink-3);
  vertical-align: 1px;
}
.tag.机构 {
  background: var(--af-up-soft);
  color: var(--af-up);
}
.tag.北向 {
  background: color-mix(in srgb, var(--af-brand) 14%, transparent);
  color: var(--af-brand);
}

.empty {
  margin: 16px 8px;
  color: var(--af-ink-3);
  font-size: 13px;
}

@media (max-width: 960px) {
  .stats { grid-template-columns: repeat(4, minmax(0, 1fr)); }
  .cols { grid-template-columns: 1fr; }
  .seat-cols { grid-template-columns: 1fr; }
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
