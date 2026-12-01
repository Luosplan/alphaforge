<script setup lang="ts">
/**
 * 市场壳：个股 / 涨停 / 热点 / 龙虎榜共用一个入口，避免侧栏重复菜单。
 */
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { MARKET_TABS } from '@/constants/nav'

const route = useRoute()
const router = useRouter()

const active = computed(() => {
  if (route.name === 'limitUp') return 'limitUp'
  if (route.name === 'anomaly') return 'anomaly'
  if (route.name === 'hotspot') return 'hotspot'
  if (route.name === 'lhb') return 'lhb'
  return 'market'
})

function go(to: string) {
  if (route.path !== to) router.push(to)
}
</script>

<template>
  <div class="market-shell">
    <div class="tabs" role="tablist">
      <button
        v-for="t in MARKET_TABS"
        :key="t.name"
        type="button"
        class="tab"
        role="tab"
        :aria-selected="active === t.name"
        :class="{ on: active === t.name }"
        @click="go(t.to)"
      >
        {{ t.label }}
      </button>
    </div>
    <div class="body">
      <router-view />
    </div>
  </div>
</template>

<style scoped>
.market-shell {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-height: 0;
  flex: 1;
}

.tabs {
  display: inline-flex;
  align-self: flex-start;
  padding: 2px;
  gap: 2px;
  border-radius: 9px;
  background: var(--af-surface-3);
}

.tab {
  min-width: 64px;
  height: 28px;
  padding: 0 12px;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: var(--af-ink-3);
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
}

.tab.on {
  background: var(--af-surface);
  color: var(--af-ink);
  box-shadow: 0 1px 2px rgba(16, 24, 40, 0.1);
}

.body {
  min-height: 0;
  flex: 1;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

/* 嵌套 router-view 出来的子页要吃满剩余高度，列表才能在面板内滚 */
.body > * {
  flex: 1;
  min-height: 0;
  min-width: 0;
}
</style>
