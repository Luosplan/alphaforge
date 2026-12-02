<script setup lang="ts">
/**
 * 短线异动：盘中谁在突然拉升、谁跌停、谁有快速大单顶起来。
 *
 * 扫描在后台常驻跑（15s 全市场网格 + 1s 差分），页面只是取结果——离开这一页
 * 也照样在记，所以「今日流水」里能看到你回来之前的那些拉升。
 * 前端盘中 1s 轮询，休市降到 2 分钟。点行进个股页看分时/成交。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '@/api'
import type { AnomalyBoard, AnomalyEvent, AnomalyItem } from '@/types'
import { useAppStore } from '@/stores/app'
import { boardClass, fmtPct, toneOf } from '@/utils/format'

type Kind = 'all' | 'surge' | 'limit_down' | 'large_buy' | 'history'

/** 流水里的一条：多一个发生时间，其余字段与实时条目同形 */
type Row = AnomalyItem & { at?: string }

const router = useRouter()
const store = useAppStore()
const loading = ref(true)
const data = ref<AnomalyBoard | null>(null)
const kind = ref<Kind>('all')
const table = ref()
let timer: number | undefined
let seq = 0

// 涨幅列在跌停档不可排序，但排序状态是表格自己的：不清掉会留下一张
// 「没有箭头却被排过序」的跌停表
watch(kind, (k) => {
  if (k === 'limit_down') table.value?.clearSort()
})

const tabs = computed(() => {
  const s = data.value?.summary
  return [
    { kind: 'all' as Kind, label: '全部', count: s?.total ?? 0 },
    { kind: 'surge' as Kind, label: '异动拉升', count: s?.surge ?? 0 },
    { kind: 'large_buy' as Kind, label: '快速大单', count: s?.large_buy ?? 0 },
    { kind: 'limit_down' as Kind, label: '跌停', count: s?.limit_down ?? 0 },
    { kind: 'history' as Kind, label: '今日流水', count: data.value?.history?.length ?? 0 },
  ]
})

const rows = computed<Row[]>(() => {
  if (kind.value === 'history') return (data.value?.history ?? []) as AnomalyEvent[]
  const items = data.value?.items ?? []
  if (kind.value === 'all') return items
  return items.filter((x) => x.kind === kind.value)
})

async function load(force = false) {
  const n = ++seq
  if (!data.value) loading.value = true
  try {
    const res = await api.anomaly('all', force)
    if (n !== seq) return
    data.value = res
  } finally {
    if (n === seq) loading.value = false
  }
}

function schedule() {
  if (timer) window.clearTimeout(timer)
  const live = data.value?.live ?? false
  // 盘中 1s：数据源本身有延迟，轮询再慢就更滞后
  const ms = live ? 1_000 : 120_000
  timer = window.setTimeout(async () => {
    if (document.visibilityState === 'visible') await load(false)
    schedule()
  }, ms)
}

function openStock(code: string) {
  router.push({ name: 'market', query: { code } })
}

function kindClass(k: string): string {
  if (k === 'surge') return 'up'
  if (k === 'large_buy') return 'hot'
  if (k === 'limit_down') return 'down'
  return 'flat'
}

onMounted(async () => {
  await load(true)
  schedule()
})
onBeforeUnmount(() => {
  if (timer) window.clearTimeout(timer)
})
</script>

<template>
  <div class="anomaly" v-loading="loading && !data">
    <header class="head panel">
      <div class="title-row">
        <div class="title">
          短线异动
          <span class="muted" v-if="data?.as_of">快照 {{ data.as_of }}</span>
        </div>
        <div class="meta muted" v-if="data">
          {{ data.session_label }}
          <template v-if="data.summary">
            · 拉升 {{ data.summary.surge }}
            · 大单 {{ data.summary.large_buy }}
            · 跌停 {{ data.summary.limit_down }}
          </template>
        </div>
      </div>
      <p class="hint">
        全市场网格 {{ data?.grid_size || 0 }} 只 / 每 {{ data?.grid_gap || 15 }}s
        · 个股差分每 {{ data?.scan_gap || 1 }}s
        <template v-if="data?.scanner">
          · 常驻扫描{{ data.scanner.running ? '运行中' : '未启动' }}
        </template>
        · 快速大单为逐笔近似
      </p>
      <div v-if="data?.sectors?.length" class="sector-chips">
        <em v-for="s in data.sectors" :key="`${s.kind}-${s.key}`" class="schip">
          {{ s.name }}<span class="n">{{ s.count }}</span>
        </em>
      </div>
      <div class="board-tabs" role="tablist">
        <button
          v-for="t in tabs"
          :key="t.kind"
          type="button"
          class="btab"
          role="tab"
          :class="{ on: kind === t.kind }"
          :aria-selected="kind === t.kind"
          @click="kind = t.kind"
        >
          {{ t.label }}
          <span class="n num">{{ t.count }}</span>
        </button>
        <span v-if="data?.grid_ts" class="grid-ts">网格 {{ data.grid_ts }}</span>
        <button type="button" class="btab refresh" @click="load(true)">刷新</button>
      </div>
    </header>

    <section class="panel list-panel">
      <div class="table-wrap" v-if="rows.length">
        <el-table ref="table" :data="rows" size="small" style="width: 100%" height="100%">
          <el-table-column label="标的" :min-width="store.isMobile ? 116 : 168">
            <template #default="{ row }">
              <button class="ident" type="button" @click="openStock(row.code)">
                <span class="nm">
                  <span class="btag" :class="boardClass(row.board_tag)" :title="row.board_name">
                    {{ row.board_tag }}
                  </span>
                  <span class="cn">{{ row.name }}</span>
                </span>
                <span class="cc num">{{ row.code }}</span>
              </button>
            </template>
          </el-table-column>
          <el-table-column v-if="kind === 'history'" label="时间" width="78" align="center">
            <template #default="{ row }">
              <span class="num dim">{{ row.at || '—' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="类型" :width="store.isMobile ? 84 : 96" align="center">
            <template #default="{ row }">
              <span class="chip" :class="kindClass(row.kind)">
                {{ row.title }}
                <i v-if="row.approx">≈</i>
              </span>
            </template>
          </el-table-column>
          <el-table-column
            v-if="!store.isMobile"
            prop="industry"
            label="行业"
            min-width="88"
            show-overflow-tooltip
          />
          <!-- 跌停档涨幅全一样，排序没有信息量，索性不给箭头 -->
          <el-table-column
            label="涨幅"
            prop="change_pct"
            :sortable="kind !== 'limit_down'"
            :sort-orders="['descending', 'ascending', null]"
            :width="store.isMobile ? 72 : 80"
            align="right"
          >
            <template #default="{ row }">
              <span class="num" :class="toneOf(row.change_pct)">{{ fmtPct(row.change_pct) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="短线Δ" :width="store.isMobile ? 72 : 80" align="right">
            <template #default="{ row }">
              <span class="num" :class="toneOf(row.delta_pct)">{{ fmtPct(row.delta_pct) }}</span>
            </template>
          </el-table-column>
          <el-table-column v-if="!store.isMobile" label="成交额" width="84" align="right">
            <template #default="{ row }">
              <span class="num">{{ row.amount.toFixed(1) }} 亿</span>
            </template>
          </el-table-column>
          <el-table-column label="说明" :min-width="store.isMobile ? 120 : 200" show-overflow-tooltip>
            <template #default="{ row }">
              <span class="detail">{{ row.detail }}</span>
            </template>
          </el-table-column>
        </el-table>
      </div>
      <div v-else class="empty">
        <template v-if="!data?.live">休市时段异动较少，跌停池仍可看；开盘后自动扫描</template>
        <template v-else-if="kind === 'history'">今天还没有记录到异动</template>
        <template v-else>这一档暂时没有异动；「今日流水」里有开盘以来的记录</template>
      </div>
    </section>
  </div>
</template>

<style scoped>
.anomaly {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
  overflow: hidden;
}

.head {
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px 14px;
}

.title-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.title {
  font-size: 15px;
  font-weight: 700;
  color: var(--af-ink);
  display: flex;
  align-items: baseline;
  gap: 8px;
}

.meta {
  font-size: 11.5px;
}

.hint {
  margin: 0;
  font-size: 11px;
  color: var(--af-ink-3);
}
/* 网格时间是「这份数据有多新」的证据，靠右与刷新按钮同一条线 */
.grid-ts {
  margin-left: auto;
  font-size: 11px;
  color: var(--af-ink-4);
  font-variant-numeric: tabular-nums;
}
.sector-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}
.schip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 1px 7px;
  border-radius: 4px;
  font-size: 11px;
  font-style: normal;
  font-weight: 500;
  background: var(--af-surface-3);
  color: var(--af-ink-2);
}
.schip .n {
  font-size: 10px;
  color: var(--af-ink-3);
  font-variant-numeric: tabular-nums;
}

.board-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.btab {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 28px;
  padding: 0 10px;
  border: 1px solid var(--af-border);
  border-radius: 7px;
  background: var(--af-surface);
  color: var(--af-ink-2);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}

.btab .n {
  font-size: 11px;
  color: var(--af-ink-3);
  font-weight: 500;
}

.btab.on {
  border-color: color-mix(in srgb, var(--af-brand) 45%, var(--af-border));
  background: var(--af-brand-soft);
  color: var(--af-brand);
}

.btab.on .n {
  color: var(--af-brand);
}

.btab.refresh {
  margin-left: auto;
  font-weight: 500;
  color: var(--af-brand);
  border-color: transparent;
  background: transparent;
}

.list-panel {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.table-wrap {
  flex: 1;
  min-height: 0;
  padding: 4px 6px 8px;
  display: flex;
  flex-direction: column;
}
.table-wrap :deep(.el-table) {
  flex: 1;
  min-height: 0;
}
.table-wrap :deep(.el-table__inner-wrapper) {
  height: 100%;
}

.ident {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 1px;
  border: 0;
  background: none;
  padding: 0;
  font: inherit;
  color: inherit;
  cursor: pointer;
  text-align: left;
  line-height: 1.3;
}

.ident:hover .cn {
  color: var(--af-brand);
}

.nm {
  display: flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
}

.cn {
  font-size: 13px;
  font-weight: 600;
  color: var(--af-ink);
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.cc {
  font-size: 10.5px;
  color: var(--af-ink-3);
}

.chip {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding: 1px 6px;
  border-radius: 4px;
  font-size: 11px;
  font-weight: 600;
  background: var(--af-surface-3);
  color: var(--af-ink-2);
}

.chip i {
  font-style: normal;
  opacity: 0.7;
  font-size: 10px;
}

.chip.up {
  background: var(--af-up-soft);
  color: var(--af-up);
}

.chip.down {
  background: var(--af-down-soft, color-mix(in srgb, var(--af-down) 14%, transparent));
  color: var(--af-down);
}

.chip.hot {
  background: color-mix(in srgb, #c45c26 16%, transparent);
  color: #c45c26;
}

.detail {
  font-size: 12px;
  color: var(--af-ink-2);
}

.empty {
  padding: 36px 16px;
  text-align: center;
  color: var(--af-ink-3);
  font-size: 13px;
}

.muted {
  color: var(--af-ink-3);
  font-weight: 400;
  font-size: 12px;
}
</style>
