<script setup lang="ts">
import { onBeforeUnmount, onMounted } from 'vue'
import { useBreakpoint } from '@/composables/useBreakpoint'
import { useAppStore } from '@/stores/app'
import SideBar from './SideBar.vue'
import TopBar from './TopBar.vue'
import BottomNav from './BottomNav.vue'
import SettingsDrawer from '@/components/SettingsDrawer.vue'
import DataStatusBar from '@/components/DataStatusBar.vue'

useBreakpoint()
const store = useAppStore()

/* 顶栏的指数与涨跌家数要在盘中自己动。`bootstrap` 只在进站时拉一次，
 * 页面开着不动的话顶栏会一直停在那一个时刻的数字上——看起来像数据坏了。 */
let timer: number | undefined

function inSession() {
  const now = new Date()
  const day = now.getDay()
  if (day === 0 || day === 6) return false
  const minutes = now.getHours() * 60 + now.getMinutes()
  return minutes >= 9 * 60 + 15 && minutes <= 15 * 60 + 5
}

onMounted(() => {
  timer = window.setInterval(() => {
    if (inSession()) store.loadMarket()
  }, 60_000)
})

onBeforeUnmount(() => {
  if (timer) window.clearInterval(timer)
})
</script>

<template>
  <div class="shell">
    <SideBar v-if="!store.isMobile" />
    <div class="main">
      <TopBar />
      <DataStatusBar />
      <main class="content">
        <router-view v-slot="{ Component }">
          <transition name="fade" mode="out-in">
            <component :is="Component" />
          </transition>
        </router-view>
      </main>
    </div>
    <BottomNav v-if="store.isMobile" />
    <!-- 抽屉只挂一次，桌面端从侧栏账号区、移动端从顶栏头像唤起 -->
    <SettingsDrawer />
  </div>
</template>

<style scoped>
/* 外层固定视口高度：滚动交给 .content 内部，文档本身不再滚。
   之前是 min-height:100vh，正文一长就把顶栏和侧栏一起推出视口。 */
.shell {
  height: 100vh;
  height: 100dvh;
  display: flex;
  align-items: stretch;
  overflow: hidden;
  background: var(--af-bg);
}

.main {
  flex: 1;
  min-width: 0;
  /* 不加这条，flex 子项的 min-height 默认是内容高度，.content 撑不高也滚不动 */
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.content {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  width: 100%;
  max-width: 1680px;
  margin: 0 auto;
  padding: 14px 16px 20px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.fade-enter-active,
.fade-leave-active {
  transition: opacity 0.14s ease;
}
.fade-enter-from {
  opacity: 0;
}
.fade-leave-to {
  opacity: 0;
}

@media (max-width: 767px) {
  .shell {
    padding-bottom: 62px;
  }
  .content {
    padding: 12px;
    gap: 12px;
  }
}
</style>
