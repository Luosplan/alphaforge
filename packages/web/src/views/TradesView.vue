<script setup lang="ts">
/**
 * 成交流水详情：从持仓页拆出来，避免主账页被长表占满。
 */
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ArrowLeft } from '@element-plus/icons-vue'
import { api } from '@/api'
import { useAppStore } from '@/stores/app'
import type { Trade, TradeStats } from '@/types'
import { fmtNum, fmtPct, toneOf } from '@/utils/format'

const router = useRouter()
const store = useAppStore()
const loading = ref(true)
const trades = ref<Trade[]>([])
const stats = ref<TradeStats | null>(null)
const side = ref<'ALL' | 'BUY' | 'SELL'>('ALL')
const strategy = ref('ALL')

const strategies = computed(() => {
  const names = new Set<string>()
  for (const t of trades.value) {
    if (t.strategy) names.add(t.strategy)
  }
  return ['ALL', ...[...names].sort()]
})

const filtered = computed(() =>
  trades.value.filter((t) => {
    if (side.value !== 'ALL' && t.side !== side.value) return false
    if (strategy.value !== 'ALL' && t.strategy !== strategy.value) return false
    return true
  }),
)

async function load() {
  loading.value = true
  try {
    const got = await api.trades()
    trades.value = got.items
    stats.value = got.stats
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="trades-page" v-loading="loading">
    <section class="head panel">
      <button class="back" type="button" @click="router.push('/portfolio')">
        <el-icon><ArrowLeft /></el-icon>
        返回持仓
      </button>
      <div class="title">
        成交流水
        <span class="muted">模拟盘全账户合并 · {{ filtered.length }} / {{ trades.length }} 笔</span>
      </div>
    </section>

    <section class="panel" v-if="stats">
      <div class="trade-stats">
        <div class="ts"><span class="k">成交笔数</span><span class="v num">{{ stats.trade_count }}</span></div>
        <div class="ts"><span class="k">已了结</span><span class="v num">{{ stats.closed_count }}</span></div>
        <div class="ts"><span class="k">胜率</span><span class="v num">{{ stats.win_rate }}%</span></div>
        <div class="ts">
          <span class="k">已实现盈亏</span>
          <span class="v num" :class="toneOf(stats.realized_pnl)">{{ fmtNum(stats.realized_pnl, 0) }}</span>
        </div>
        <div class="ts">
          <span class="k">累计费用</span>
          <span class="v num">{{ fmtNum(stats.total_fee + stats.total_tax, 0) }}</span>
        </div>
        <div class="ts"><span class="k">费用 / 毛利</span><span class="v num">{{ stats.cost_ratio }}%</span></div>
      </div>
    </section>

    <section class="panel">
      <div class="filters">
        <el-radio-group v-model="side" size="small">
          <el-radio-button value="ALL">全部</el-radio-button>
          <el-radio-button value="BUY">买入</el-radio-button>
          <el-radio-button value="SELL">卖出</el-radio-button>
        </el-radio-group>
        <el-select v-model="strategy" size="small" style="width: 140px">
          <el-option
            v-for="s in strategies"
            :key="s"
            :label="s === 'ALL' ? '全部策略' : s"
            :value="s"
          />
        </el-select>
      </div>

      <div class="table-wrap">
        <el-table :data="filtered" size="small" style="width: 100%" max-height="640">
          <el-table-column label="成交时间" :width="store.isMobile ? 72 : 118" align="center">
            <template #default="{ row }">
              <div class="cell-time">
                <span class="num">{{ store.isMobile ? row.trade_date.slice(5) : row.trade_date }}</span>
                <span class="sub num">{{ row.trade_time || '—' }}</span>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="标的" :min-width="store.isMobile ? 96 : 150">
            <template #default="{ row }">
              <button class="ident" type="button" @click="router.push({ name: 'market', query: { code: row.code } })">
                <span class="cn">{{ row.name }}</span>
                <span class="cc num">{{ row.code }}</span>
              </button>
            </template>
          </el-table-column>
          <el-table-column label="方向" :width="store.isMobile ? 66 : 80" align="center">
            <template #default="{ row }">
              <span class="chip" :class="row.side === 'BUY' ? 'up' : 'down'">
                {{ row.side === 'BUY' ? '买入' : '卖出' }}
              </span>
            </template>
          </el-table-column>
          <el-table-column label="成交价" :width="store.isMobile ? 72 : 100" align="right">
            <template #default="{ row }">
              <div class="cell-px">
                <span class="num">{{ row.price.toFixed(2) }}</span>
                <span class="sub num" :class="toneOf(row.change_pct)">{{ fmtPct(row.change_pct) }}</span>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="数量" :width="store.isMobile ? 72 : 88" align="right">
            <template #default="{ row }"><span class="num">{{ row.shares }}</span></template>
          </el-table-column>
          <el-table-column v-if="!store.isMobile" label="金额" width="108" align="right">
            <template #default="{ row }"><span class="num">{{ fmtNum(row.amount, 0) }}</span></template>
          </el-table-column>
          <el-table-column v-if="!store.isMobile" label="盈亏" width="100" align="right">
            <template #default="{ row }">
              <span class="num" :class="row.pnl == null ? '' : toneOf(row.pnl)">
                {{ row.pnl == null ? '—' : fmtNum(row.pnl, 0) }}
              </span>
            </template>
          </el-table-column>
          <el-table-column v-if="store.device === 'desktop'" prop="strategy" label="策略" width="88" />
          <el-table-column v-if="!store.isMobile" label="备注" min-width="140">
            <template #default="{ row }"><span class="muted">{{ row.note }}</span></template>
          </el-table-column>
        </el-table>
        <div v-if="!filtered.length" class="empty">没有符合筛选的成交</div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.trades-page {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.panel {
  background: var(--af-surface);
  border: 1px solid var(--af-border);
  border-radius: 12px;
  padding: 14px 16px;
}

.head {
  display: flex;
  align-items: center;
  gap: 12px;
}

.back {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 28px;
  padding: 0 10px;
  border: 1px solid var(--af-border);
  border-radius: 7px;
  background: var(--af-surface-2);
  color: var(--af-ink-2);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}

.title {
  display: flex;
  align-items: baseline;
  gap: 10px;
  font-size: 15px;
  font-weight: 650;
  color: var(--af-ink);
}

.muted {
  font-size: 12px;
  font-weight: 400;
  color: var(--af-ink-3);
}

.trade-stats {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 10px;
}

.ts {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.ts .k {
  font-size: 11px;
  color: var(--af-ink-4);
}

.ts .v {
  font-size: 15px;
  font-weight: 650;
}

.filters {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;
}

.table-wrap {
  overflow: auto;
}

.cell-time,
.cell-px {
  display: flex;
  flex-direction: column;
  gap: 1px;
  line-height: 1.25;
}

.sub {
  font-size: 10.5px;
  color: var(--af-ink-3);
}

.ident {
  display: flex;
  flex-direction: column;
  gap: 1px;
  border: 0;
  background: none;
  padding: 0;
  text-align: left;
  cursor: pointer;
  font: inherit;
  color: inherit;
}

.ident:hover .cn {
  color: var(--af-brand);
}

.cn {
  font-weight: 600;
}

.cc {
  font-size: 10.5px;
  color: var(--af-ink-3);
}

.chip {
  display: inline-grid;
  place-items: center;
  height: 20px;
  padding: 0 7px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
  background: var(--af-surface-3);
}

.chip.up {
  background: color-mix(in srgb, var(--af-up) 12%, transparent);
  color: var(--af-up);
}

.chip.down {
  background: color-mix(in srgb, var(--af-down) 12%, transparent);
  color: var(--af-down);
}

.num {
  font-variant-numeric: tabular-nums;
}

.empty {
  padding: 28px 12px;
  text-align: center;
  color: var(--af-ink-3);
  font-size: 12.5px;
}

@media (max-width: 899px) {
  .trade-stats {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}
</style>
