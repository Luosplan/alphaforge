import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

const routes = [
  { path: '/', name: 'overview', component: () => import('@/views/OverviewView.vue'), meta: { title: '今日' } },
  {
    path: '/market',
    component: () => import('@/views/MarketShell.vue'),
    meta: { title: '市场' },
    children: [
      { path: '', name: 'market', component: () => import('@/views/MarketView.vue'), meta: { title: '市场' } },
      { path: 'limit-up', name: 'limitUp', component: () => import('@/views/LimitUpView.vue'), meta: { title: '涨停' } },
      { path: 'anomaly', name: 'anomaly', component: () => import('@/views/AnomalyView.vue'), meta: { title: '异动' } },
      { path: 'hotspot', name: 'hotspot', component: () => import('@/views/HotspotView.vue'), meta: { title: '热点' } },
      { path: 'lhb', name: 'lhb', component: () => import('@/views/LhbView.vue'), meta: { title: '龙虎榜' } },
    ],
  },
  { path: '/screener', name: 'screener', component: () => import('@/views/ScreenerView.vue'), meta: { title: '选股' } },
  { path: '/portfolio', name: 'portfolio', component: () => import('@/views/PortfolioView.vue'), meta: { title: '持仓' } },
  { path: '/portfolio/trades', name: 'trades', component: () => import('@/views/TradesView.vue'), meta: { title: '成交流水' } },
  { path: '/lab', name: 'lab', component: () => import('@/views/LabView.vue'), meta: { title: '策略' } },
  { path: '/ai', name: 'ai', component: () => import('@/views/AnalyzeView.vue'), meta: { title: 'AI 分析' } },
  { path: '/data', name: 'data', component: () => import('@/views/DataView.vue'), meta: { title: '数据' } },
  { path: '/watch', name: 'watch', component: () => import('@/views/WatchView.vue'), meta: { title: '盯盘' } },
  { path: '/journal', name: 'journal', component: () => import('@/views/JournalView.vue'), meta: { title: '日记' } },
  // 旧入口：热点/龙虎/知识库并进市场或策略，避免两套菜单并存
  { path: '/hotspot', redirect: '/market/hotspot' },
  { path: '/lhb', redirect: '/market/lhb' },
  { path: '/knowledge', redirect: { name: 'lab', query: { tab: 'docs' } } },
  { path: '/login', name: 'login', component: () => import('@/views/LoginView.vue'), meta: { title: '登录', public: true, shell: false } },
  { path: '/:pathMatch(.*)*', redirect: '/' },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
  // 同页只改 query（行情页切标的走 replace({query})）时**不要**动滚动位置。
  scrollBehavior: (to, from, savedPosition) => {
    if (savedPosition) return savedPosition
    if (to.path === from.path) return false
    return { top: 0 }
  },
})

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  if (!auth.checked) await auth.check()

  if (to.meta.public) {
    if (auth.authenticated && !auth.mustChange && to.name === 'login') {
      const redirect = typeof to.query.redirect === 'string' ? to.query.redirect : '/'
      return redirect.startsWith('/login') ? '/' : redirect
    }
    return true
  }

  if (!auth.authenticated || auth.mustChange) {
    return { name: 'login', query: to.fullPath === '/' ? {} : { redirect: to.fullPath } }
  }
  return true
})

router.afterEach((to) => {
  const title = (to.meta.title as string) || '工作台'
  document.title = `${title} · AlphaForge`
})

export default router
