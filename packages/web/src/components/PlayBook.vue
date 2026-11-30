<script setup lang="ts">
import { computed } from 'vue'
import type { PlanStep } from '@/types'

const props = withDefaults(defineProps<{ steps?: PlanStep[]; limit?: number }>(), {
  steps: () => [],
  limit: 0,
})

const rows = computed(() => (props.limit > 0 ? props.steps.slice(0, props.limit) : props.steps))
const hidden = computed(() => Math.max(props.steps.length - rows.value.length, 0))
</script>

<template>
  <ol v-if="rows.length" class="pb">
    <li v-for="(s, i) in rows" :key="i" class="pb-row">
      <span class="pb-time num">{{ s.time }}</span>
      <span class="pb-text" :class="s.tone">{{ s.text }}</span>
    </li>
    <li v-if="hidden" class="pb-more">还有 {{ hidden }} 步，看「计划详情」</li>
  </ol>
</template>

<style scoped>
.pb {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin: 0;
  padding: 0;
  list-style: none;
}

/* 时间列按最长那条撑开（整列一起对齐），不写死像素：「拿满 20 天」比「盘中」宽得多 */
.pb-row {
  display: grid;
  grid-template-columns: minmax(56px, max-content) minmax(0, 1fr);
  gap: 8px;
  align-items: baseline;
  font-size: 11px;
  line-height: 1.5;
}

/* 左边缘对齐才像一张时刻表，而不是一串备注 */
.pb-time {
  color: var(--af-ink-3);
  font-size: 10.5px;
  letter-spacing: -0.01em;
}

.pb-text {
  color: var(--af-ink-2);
}

.pb-text.brand {
  color: var(--af-brand-ink);
}

.pb-text.up {
  color: var(--af-up);
}

.pb-text.down {
  color: var(--af-down);
}

.pb-text.warn {
  color: var(--af-warn);
}

.pb-more {
  padding-left: 64px;
  font-size: 10.5px;
  color: var(--af-ink-4);
}
</style>
