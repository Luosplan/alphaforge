<script setup lang="ts">
/**
 * 每日涨停榜：按连板数分层看谁在板上。
 *
 * 热点页讲题材故事；这里只回答「今天涨停有哪些、几板、封得怎么样」。
 * 板数页签由当日实际高度动态生成，没有 5 板就不显示空页签。
 */
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '@/api'
import type { LimitUpBoard, LimitUpStock } from '@/types'
import { useAppStore } from '@/stores/app'
import { boardClass, fmtPct, toneOf } from '@/utils/format'

const router = useRouter()
const store = useAppStore()
const loading = ref(true)
const data = ref<LimitUpBoard | null>(null)
/** 0 = 全部；其余按 boards 过滤 */
const boardFilter = ref(0)

async function load(date?: string) {
  loading.value = true
  try {
    data.value = await api.limitUp(date)
    // 切日之后若当前板数当天没有，退回全部
    if (boardFilter.value > 0 && !data.value.summary.some((s) => s.boards === boardFilter.value)) {
      boardFilter.value = 0
    }
  } finally {
    loading.value = false
  }
}

const tabs = computed(() => {
  const summary = data.value?.summary ?? []
  return [
    { boards: 0, label: '全部', count: data.value?.total ?? 0 },
    ...summary.map((s) => ({ boards: s.boards, label: s.label, count: s.count })),
  ]
})

const rows = computed<LimitUpStock[]>(() => {
  if (!data.value) return []
  if (!boardFilter.value) return data.value.items
  const tier = data.value.tiers.find((t) => t.boards === boardFilter.value)
  return tier?.items ?? []
})

function openStock(code: string) {
  router.push({ name: 'market', query: { code } })
}

function sealText(n: number): string {
  if (!n) return '—'
  return n >= 1 ? n.toFixed(2) : n.toFixed(3)
}

onMounted(() => load())
</script>

<template>
  <div class="zt" v-loading="loading">
    <header class="head panel">
      <div class="title-row">
        <div class="title">
          每日涨停
          <span class="muted" v-if="data?.date">{{ data.date }}</span>
        </div>
        <div class="meta muted" v-if="data">
          共 {{ data.total }} 家
          <template v-if="data.max_boards"> · 最高 {{ data.max_boards }} 板</template>
          <template v-if="data.down_total"> · 跌停 {{ data.down_total }}</template>
          <template v-if="data.local"> · 本地兜底（无封单）</template>
        </div>
      </div>
      <div class="board-tabs" role="tablist">
        <button
          v-for="t in tabs"
          :key="t.boards"
          type="button"
          class="btab"
          role="tab"
          :class="{ on: boardFilter === t.boards }"
          :aria-selected="boardFilter === t.boards"
          @click="boardFilter = t.boards"
        >
          {{ t.label }}
          <span class="n num">{{ t.count }}</span>
        </button>
      </div>
    </header>

    <section class="panel list-panel">
      <div class="table-wrap" v-if="rows.length">
        <el-table :data="rows" size="small" style="width: 100%" height="100%">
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
          <el-table-column label="板数" :width="store.isMobile ? 64 : 78" align="center">
            <template #default="{ row }">
              <span class="chip" :class="row.boards >= 3 ? 'hot' : row.boards >= 2 ? 'up' : 'flat'">
                {{ row.boards_label }}
              </span>
            </template>
          </el-table-column>
          <el-table-column
            v-if="!store.isMobile"
            prop="industry"
            label="行业"
            min-width="96"
            show-overflow-tooltip
          />
          <el-table-column label="涨幅" :width="store.isMobile ? 72 : 80" align="right">
            <template #default="{ row }">
              <span class="num" :class="toneOf(row.change_pct)">{{ fmtPct(row.change_pct) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="成交额" :width="store.isMobile ? 72 : 88" align="right">
            <template #default="{ row }">
              <span class="num">{{ row.amount.toFixed(1) }} 亿</span>
            </template>
          </el-table-column>
          <el-table-column v-if="!store.isMobile" label="封单" width="80" align="right">
            <template #default="{ row }">
              <span class="num">{{ sealText(row.seal_fund) }}<template v-if="row.seal_fund"> 亿</template></span>
            </template>
          </el-table-column>
          <el-table-column v-if="!store.isMobile" label="首封" width="78" align="center">
            <template #default="{ row }">
              <span class="num muted">{{ row.first_seal ? row.first_seal.slice(0, 5) : '—' }}</span>
            </template>
          </el-table-column>
          <el-table-column v-if="!store.isMobile" label="炸板" width="64" align="center">
            <template #default="{ row }">
              <span class="num" :class="row.broken ? 'down' : 'muted'">{{ row.broken || '—' }}</span>
            </template>
          </el-table-column>
          <el-table-column v-if="!store.isMobile" label="龙头分" width="72" align="right">
            <template #default="{ row }">
              <span class="num">{{ row.score }}</span>
            </template>
          </el-table-column>
        </el-table>
      </div>
      <div v-else class="empty">
        {{ data?.available === false ? '这一天没有涨停数据' : '这一档暂时没有票' }}
      </div>
    </section>
  </div>
</template>

<style scoped>
.zt {
  display: flex;
  flex-direction: column;
  gap: 12px;
  flex: 1;
  min-height: 0;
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

.nm {
  display: flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
}

.ident:hover .cn {
  color: var(--af-brand);
}

.cn {
  font-size: 13px;
  font-weight: 600;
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
  padding: 1px 7px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 650;
  line-height: 1.5;
}

.chip.flat {
  background: var(--af-surface-3);
  color: var(--af-ink-2);
}

.chip.up {
  background: color-mix(in srgb, var(--af-up) 14%, transparent);
  color: var(--af-up);
}

.chip.hot {
  background: color-mix(in srgb, var(--af-brand) 16%, transparent);
  color: var(--af-brand);
}

.empty {
  padding: 36px 16px;
  text-align: center;
  color: var(--af-ink-3);
  font-size: 12.5px;
}

.muted {
  color: var(--af-ink-3);
  font-weight: 500;
}
</style>
