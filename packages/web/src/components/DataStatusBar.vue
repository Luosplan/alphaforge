<script setup lang="ts">
/**
 * 顶栏工作条：只做状态摘要 + 快捷动作。
 * 完整同步界面在 `/data`，避免再开弹窗 / 展开面板抢主内容。
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useAppStore } from '@/stores/app'
import { api } from '@/api'

const router = useRouter()
const store = useAppStore()
const busy = ref(false)
const tickBusy = ref(false)
const paperStale = ref(false)

const status = computed(() => store.dataStatus)
const ready = computed(() => status.value?.ready ?? false)
const sync = computed(() => status.value?.sync)
const running = computed(() => sync.value?.running ?? false)

const coverage = computed(() => {
  const symbols = status.value?.symbols ?? 0
  return symbols ? `全 A ${symbols} 只` : '尚未同步'
})

const asOf = computed(() => {
  const date = status.value?.trade_date
  if (!date) return '无行情数据'
  const ts = store.market?.live_ts
  return ts && ts.length >= 16 ? `实时 ${ts.slice(11, 16)} · 日线 ${date}` : `截至 ${date}`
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

const headline = computed(() => {
  if (running.value) {
    const s = sync.value
    const parts = [stepName.value]
    if (s && s.total > 1) parts.push(`总 ${Math.round(s.overall)}%`)
    if (s?.eta && s.eta > 3) parts.push(`剩 ${fmtDur(s.eta)}`)
    return parts.join(' · ')
  }
  if (!ready.value) return '数据未就绪'
  if (paperStale.value) return '模拟盘待推进'
  return asOf.value
})

const indeterminate = computed(() => (sync.value?.total ?? 0) <= 1)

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

async function refreshPaper() {
  try {
    const pf = await api.portfolio()
    paperStale.value = Boolean(pf.meta?.paper_stale)
  } catch {
    paperStale.value = false
  }
}

async function startSync() {
  busy.value = true
  try {
    await api.dataSync('all', 24, false)
    ElMessage.success('同步已开始')
    await store.loadDataStatus()
    startPolling()
  } catch (err) {
    ElMessage.warning(err instanceof Error ? err.message : '发起同步失败')
  } finally {
    busy.value = false
  }
}

async function catchUpPaper() {
  tickBusy.value = true
  try {
    await api.labTick()
    ElMessage.success('模拟盘已推进')
    await refreshPaper()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '推进失败')
  } finally {
    tickBusy.value = false
  }
}

onMounted(async () => {
  await store.loadDataStatus()
  await refreshPaper()
  if (running.value) startPolling()
})

onBeforeUnmount(stopPolling)
</script>

<template>
  <div class="dbar" :class="{ warn: !ready || paperStale, syncing: running }">
    <span class="dot" />
    <span class="txt">{{ coverage }}</span>
    <span class="sep" />
    <span class="txt num head">{{ headline }}</span>
    <span v-if="running" class="prog-track" :class="{ indet: indeterminate }">
      <span class="prog-fill" :style="{ width: `${sync?.overall ?? 0}%` }" />
    </span>
    <span class="spacer" />

    <button
      v-if="paperStale && !running"
      class="act warn-act"
      type="button"
      :disabled="tickBusy"
      @click="catchUpPaper"
    >
      {{ tickBusy ? '推进中…' : '推进' }}
    </button>
    <button class="act primary" type="button" :disabled="busy || running" @click="startSync">
      {{ running ? '同步中' : '同步' }}
    </button>
    <button class="link" type="button" @click="router.push('/data')">数据中心</button>
  </div>
</template>

<style scoped>
.dbar {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 0 16px;
  height: 34px;
  border-bottom: 1px solid var(--af-border);
  background: var(--af-surface-2);
  font-size: 11.5px;
  color: var(--af-ink-3);
  flex-shrink: 0;
}

.dbar.warn {
  background: color-mix(in srgb, var(--af-warn, #b54708) 6%, transparent);
}

.dbar.syncing {
  background: color-mix(in srgb, var(--af-brand) 5%, var(--af-surface-2));
}

.dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--af-brand);
  flex-shrink: 0;
}

.warn .dot {
  background: var(--af-warn, #b54708);
}

.txt {
  white-space: nowrap;
}

.head {
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: min(48vw, 420px);
  color: var(--af-ink-2);
}

.num {
  font-variant-numeric: tabular-nums;
}

.sep {
  width: 1px;
  height: 11px;
  background: var(--af-border);
}

.spacer {
  flex: 1;
}

.prog-track {
  width: 64px;
  height: 4px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--af-brand) 18%, transparent);
  overflow: hidden;
  flex: 0 0 auto;
}

.prog-fill {
  display: block;
  height: 100%;
  border-radius: 999px;
  background: var(--af-brand);
  transition: width 0.4s ease;
}

.indet .prog-fill {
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

.act {
  height: 24px;
  padding: 0 10px;
  border: 1px solid var(--af-border);
  border-radius: 6px;
  background: var(--af-surface);
  color: var(--af-ink-2);
  font-size: 11.5px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
}

.act:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.act.primary {
  border-color: color-mix(in srgb, var(--af-brand) 35%, var(--af-border));
  background: color-mix(in srgb, var(--af-brand) 10%, var(--af-surface));
  color: var(--af-brand);
}

.act.warn-act {
  border-color: color-mix(in srgb, var(--af-warn, #b54708) 35%, var(--af-border));
  background: color-mix(in srgb, var(--af-warn, #b54708) 10%, var(--af-surface));
  color: var(--af-warn, #b54708);
}

.link {
  border: 0;
  background: none;
  color: var(--af-brand);
  font-size: 11.5px;
  font-weight: 600;
  cursor: pointer;
  padding: 0 2px;
}

.link:hover {
  text-decoration: underline;
}

@media (max-width: 599px) {
  .dbar {
    padding: 0 10px;
  }
  .head {
    max-width: 34vw;
  }
}
</style>
