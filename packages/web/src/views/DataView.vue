<script setup lang="ts">
/**
 * 数据中心：同步、库状态、来源口径独立成页。
 *
 * 以前塞在顶栏弹窗里——主操作被藏起来，进度也要钻进去才看得见。
 * 这一页是唯一完整入口；顶栏工作条只保留快捷「同步 / 推进」。
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useAppStore } from '@/stores/app'
import { api } from '@/api'

const store = useAppStore()
const busy = ref(false)
const tickBusy = ref(false)
const paperStale = ref(false)
const paperAsOf = ref<string | null>(null)

const status = computed(() => store.dataStatus)
const ready = computed(() => status.value?.ready ?? false)
const sync = computed(() => status.value?.sync)
const running = computed(() => sync.value?.running ?? false)

const dbSize = computed(() => {
  const mb = status.value?.db_size_mb ?? 0
  return mb >= 1024 ? `${(mb / 1024).toFixed(2)} GB` : `${mb.toFixed(0)} MB`
})

const stepLabel: Record<string, string> = {
  universe: '标的名单',
  fundamentals: 'ROE / 行业',
  bonus: '分红送配',
  daily: '日线',
  flow: '资金流',
  index: '指数',
  factor: '因子',
  sector: '概念板块',
  lhb: '龙虎榜',
  starting: '启动中',
}

function fmtTime(value: string | null | undefined) {
  if (!value) return '—'
  return value.replace('T', ' ').slice(0, 16)
}

function fmtDur(seconds: number) {
  const s = Math.max(0, Math.round(seconds))
  if (s < 60) return `${s} 秒`
  const m = Math.floor(s / 60)
  const rest = s % 60
  return rest ? `${m} 分 ${rest} 秒` : `${m} 分`
}

const stepName = computed(
  () => sync.value?.label || stepLabel[sync.value?.step ?? ''] || sync.value?.step || '准备',
)
const indeterminate = computed(() => (sync.value?.total ?? 0) <= 1)
const elapsedText = computed(() => (sync.value?.elapsed ? fmtDur(sync.value.elapsed) : ''))

let timer: number | undefined

function stopPolling() {
  if (timer) window.clearInterval(timer)
  timer = undefined
}

function startPolling() {
  if (timer) return
  timer = window.setInterval(async () => {
    await store.loadDataStatus()
    if (!store.dataStatus?.sync?.running) {
      stopPolling()
      await refreshPaper()
    }
  }, 2000)
}

async function refresh() {
  await Promise.all([store.loadDataStatus(), store.loadDataSources()])
}

async function refreshPaper() {
  try {
    const pf = await api.portfolio()
    paperStale.value = Boolean(pf.meta?.paper_stale)
    paperAsOf.value = pf.meta?.trade_date ?? null
  } catch {
    paperStale.value = false
  }
}

async function startSync(only: 'all' | 'daily', force = false) {
  busy.value = true
  try {
    await api.dataSync(only, 24, force)
    ElMessage.success(only === 'daily' ? '开始补日线' : force ? '强制重跑已开始' : '同步已开始')
    await refresh()
    startPolling()
  } catch (err) {
    ElMessage.warning(err instanceof Error ? err.message : '发起同步失败，可能已有任务在跑')
  } finally {
    busy.value = false
  }
}

async function catchUpPaper() {
  tickBusy.value = true
  try {
    await api.labTick()
    ElMessage.success('模拟盘已推进到最新交易日')
    await refreshPaper()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '推进失败')
  } finally {
    tickBusy.value = false
  }
}

onMounted(async () => {
  await refresh()
  await refreshPaper()
  if (running.value) startPolling()
})

onBeforeUnmount(stopPolling)
</script>

<template>
  <div class="data-page">
    <section class="hero panel">
      <div class="hero-main">
        <div class="hero-title">
          数据中心
          <span class="chip" :class="ready ? 'ok' : 'warn'">{{ ready ? '已就绪' : '未就绪' }}</span>
          <span v-if="paperStale" class="chip warn">模拟盘待推进</span>
        </div>
        <p class="hero-sub">
          日线同步 → 推进模拟盘 → 持仓入账。三步都在这里完成，不再钻弹窗。
        </p>
      </div>
      <div class="hero-acts">
        <button class="btn" type="button" :disabled="busy || running" @click="startSync('daily')">
          只补日线
        </button>
        <button class="btn" type="button" :disabled="busy || running" @click="startSync('all', true)">
          强制重跑
        </button>
        <button
          v-if="paperStale"
          class="btn warn"
          type="button"
          :disabled="tickBusy || running"
          @click="catchUpPaper"
        >
          {{ tickBusy ? '推进中…' : '推进模拟盘' }}
        </button>
        <button class="btn primary" type="button" :disabled="busy || running" @click="startSync('all')">
          {{ running ? '同步中…' : busy ? '启动…' : '同步全部' }}
        </button>
      </div>
    </section>

    <section v-if="running" class="panel progress">
      <div class="block-head">
        正在同步 · {{ stepName }}
        <span class="muted num" v-if="elapsedText">
          已用 {{ elapsedText }}{{ sync?.eta ? ` · 约剩 ${fmtDur(sync.eta)}` : '' }}
        </span>
      </div>
      <div class="p-bar" :class="{ indet: indeterminate }">
        <span class="p-fill" :style="{ width: `${sync?.overall ?? 0}%` }" />
      </div>
      <div class="p-meta">
        <span class="num">
          <template v-if="indeterminate">
            第 {{ (sync?.steps_done ?? 0) + 1 }}/{{ sync?.steps_total || 1 }} 步
          </template>
          <template v-else>
            总进度 {{ Math.round(sync?.overall ?? 0) }}%
            <template v-if="(sync?.steps_total ?? 0) > 1">
              · 第 {{ (sync?.steps_done ?? 0) + 1 }}/{{ sync?.steps_total }} 步
            </template>
          </template>
        </span>
        <span class="num" v-if="(sync?.total ?? 0) > 1">
          {{ sync?.done.toLocaleString() }} / {{ sync?.total?.toLocaleString() }} 只
        </span>
      </div>
      <div class="p-msg muted" v-if="sync?.message">{{ sync?.message }}</div>
    </section>

    <section class="strip">
      <div class="kv">
        <span class="k">覆盖标的</span>
        <span class="v num">{{ status?.symbols ?? 0 }} 只</span>
      </div>
      <div class="kv">
        <span class="k">行情截止</span>
        <span class="v num">{{ status?.trade_date ?? '—' }}</span>
      </div>
      <div class="kv">
        <span class="k">本地库</span>
        <span class="v num">{{ dbSize }}</span>
      </div>
      <div class="kv">
        <span class="k">最近同步</span>
        <span class="v num">{{ fmtTime(status?.last_sync) }}</span>
      </div>
      <div class="kv">
        <span class="k">模拟盘</span>
        <span class="v num" :class="{ warn: paperStale }">
          {{ paperStale ? `待推进${paperAsOf ? ` · ${paperAsOf}` : ''}` : '已对齐' }}
        </span>
      </div>
    </section>

    <div class="cols">
      <section class="panel">
        <div class="block-head">数据来源</div>
        <div v-for="src in store.dataSources?.sources ?? []" :key="src.name" class="src">
          <span class="src-name">{{ src.name }}</span>
          <span class="src-role">{{ src.role }}</span>
        </div>
        <ul class="notes" v-if="(store.dataSources?.notes ?? []).length">
          <li v-for="note in store.dataSources?.notes ?? []" :key="note">{{ note }}</li>
        </ul>
      </section>

      <section class="panel">
        <div class="block-head">最近同步记录</div>
        <table class="runs">
          <thead>
            <tr>
              <th>步骤</th>
              <th>状态</th>
              <th class="r">行数</th>
              <th class="r">完成时间</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(run, i) in status?.runs ?? []" :key="i">
              <td>{{ stepLabel[run.step] ?? run.step }}</td>
              <td :class="run.status === 'fail' ? 'fail' : ''">
                {{ run.status === 'ok' ? '成功' : run.status === 'fail' ? '失败' : run.status }}
                <span v-if="run.note" class="muted" :title="run.note">· {{ run.note }}</span>
              </td>
              <td class="r num">{{ run.rows == null ? '—' : run.rows.toLocaleString() }}</td>
              <td class="r num muted">{{ fmtTime(run.finished) }}</td>
            </tr>
            <tr v-if="!(status?.runs ?? []).length">
              <td colspan="4" class="muted">还没有跑过同步</td>
            </tr>
          </tbody>
        </table>
      </section>
    </div>
  </div>
</template>

<style scoped>
.data-page {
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

.hero {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}

.hero-title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 16px;
  font-weight: 650;
  color: var(--af-ink);
}

.hero-sub {
  margin: 6px 0 0;
  font-size: 12.5px;
  color: var(--af-ink-3);
  line-height: 1.5;
}

.hero-acts {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.chip {
  height: 20px;
  padding: 0 7px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
  display: inline-grid;
  place-items: center;
  background: var(--af-surface-3);
  color: var(--af-ink-3);
}

.chip.ok {
  background: color-mix(in srgb, var(--af-brand) 12%, transparent);
  color: var(--af-brand);
}

.chip.warn {
  background: color-mix(in srgb, var(--af-warn, #b54708) 12%, transparent);
  color: var(--af-warn, #b54708);
}

.btn {
  height: 32px;
  padding: 0 12px;
  border-radius: 8px;
  border: 1px solid var(--af-border);
  background: var(--af-surface);
  color: var(--af-ink-2);
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
}

.btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.btn.primary {
  border-color: color-mix(in srgb, var(--af-brand) 35%, var(--af-border));
  background: color-mix(in srgb, var(--af-brand) 10%, var(--af-surface));
  color: var(--af-brand);
}

.btn.warn {
  border-color: color-mix(in srgb, var(--af-warn, #b54708) 35%, var(--af-border));
  background: color-mix(in srgb, var(--af-warn, #b54708) 10%, var(--af-surface));
  color: var(--af-warn, #b54708);
}

.strip {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 10px;
}

.kv {
  background: var(--af-surface);
  border: 1px solid var(--af-border);
  border-radius: 10px;
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.kv .k {
  font-size: 11px;
  color: var(--af-ink-4);
}

.kv .v {
  font-size: 15px;
  font-weight: 650;
  color: var(--af-ink);
}

.kv .v.warn {
  color: var(--af-warn, #b54708);
}

.cols {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.25fr);
  gap: 14px;
}

.block-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 10px;
  font-size: 13px;
  font-weight: 650;
  color: var(--af-ink);
}

.src {
  display: flex;
  gap: 10px;
  font-size: 12.5px;
  padding: 6px 0;
  border-bottom: 1px dashed var(--af-border);
}

.src-name {
  width: 88px;
  flex-shrink: 0;
  font-weight: 600;
}

.src-role {
  color: var(--af-ink-3);
}

.notes {
  margin: 10px 0 0;
  padding-left: 16px;
  font-size: 12px;
  line-height: 1.7;
  color: var(--af-ink-3);
}

.runs {
  width: 100%;
  border-collapse: collapse;
  font-size: 12.5px;
}

.runs th,
.runs td {
  text-align: left;
  padding: 7px 8px;
  border-bottom: 1px solid var(--af-border);
}

.runs th {
  font-weight: 500;
  color: var(--af-ink-4);
  font-size: 11px;
}

.runs .r {
  text-align: right;
}

.fail {
  color: var(--af-warn, #b54708);
  font-weight: 600;
}

.muted {
  color: var(--af-ink-4);
}

.num {
  font-variant-numeric: tabular-nums;
}

.p-bar {
  height: 7px;
  border-radius: 999px;
  background: var(--af-surface-3);
  overflow: hidden;
}

.p-fill {
  display: block;
  height: 100%;
  border-radius: 999px;
  background: var(--af-brand);
  transition: width 0.4s ease;
}

.p-meta {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  margin-top: 8px;
  font-size: 12px;
  color: var(--af-ink-2);
}

.p-msg {
  margin-top: 4px;
  font-size: 11.5px;
}

.indet .p-fill {
  width: 38% !important;
  transition: none;
  animation: af-indet 1.15s ease-in-out infinite;
}

@keyframes af-indet {
  0% {
    transform: translateX(-100%);
  }
  100% {
    transform: translateX(300%);
  }
}

@media (max-width: 899px) {
  .strip,
  .cols {
    grid-template-columns: 1fr 1fr;
  }
}

@media (max-width: 599px) {
  .strip,
  .cols {
    grid-template-columns: 1fr;
  }
}
</style>
