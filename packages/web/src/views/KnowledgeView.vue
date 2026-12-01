<script setup lang="ts">
/**
 * 知识库：每种策略一篇经验 md + 流程说明。
 *
 * 只渲染 md：要回答的是「试过什么、为何亏、怎么改」，不是当日结构化面板。
 * `embedded`：嵌在策略页签里时收掉外层大标题，避免和 Lab 页签文案叠两层。
 */
import { onMounted, ref } from 'vue'
import { api } from '@/api'
import type { StrategyDocItem } from '@/types'
import MarkdownDoc from '@/components/MarkdownDoc.vue'

withDefaults(defineProps<{ embedded?: boolean }>(), { embedded: false })

const loading = ref(true)
const items = ref<StrategyDocItem[]>([])
const active = ref('')
const doc = ref('')

async function loadDoc(id: string) {
  active.value = id
  const got = await api.strategyDoc(id)
  doc.value = got.markdown
}

async function loadIndex() {
  loading.value = true
  try {
    const got = await api.strategyDocs()
    items.value = got.items ?? []
    const next = items.value.some((d) => d.id === active.value)
      ? active.value
      : (items.value[0]?.id ?? '')
    if (next) await loadDoc(next)
    else {
      active.value = ''
      doc.value = ''
    }
  } finally {
    loading.value = false
  }
}

onMounted(loadIndex)
</script>

<template>
  <div class="docs" :class="{ embedded }" v-loading="loading">
    <section v-if="!embedded" class="d-head">
      <div class="d-title">
        知识库
        <span class="muted">策略经验与系统流程：提高收益、控制回撤、亏损归因与反思</span>
      </div>
    </section>

    <div class="d-grid">
      <aside class="d-list">
        <button
          v-for="d in items"
          :key="d.id"
          type="button"
          class="d-item"
          :class="{ active: active === d.id }"
          @click="loadDoc(d.id)"
        >
          <span class="d-date">{{ d.name }}</span>
          <span class="d-fact">{{ d.summary }}</span>
        </button>
        <div v-if="!items.length" class="d-empty">
          还没有策略经验文档。<br>
          在 <code>data/strategy-docs/</code> 下按策略 id 放一篇 md。
        </div>
      </aside>

      <article class="d-body">
        <MarkdownDoc v-if="doc" :text="doc" />
        <div v-else class="d-empty-body">
          选左侧一篇策略经验。改策略参数、回测有结论、或复盘出心得时，写进对应 md。
        </div>
      </article>
    </div>
  </div>
</template>

<style scoped>
.docs {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-height: 0;
  flex: 1;
}

.docs.embedded {
  gap: 0;
}

.d-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 14px;
  border: 1px solid var(--af-border);
  border-radius: var(--af-radius);
  background: var(--af-surface);
}

.d-title {
  display: flex;
  align-items: baseline;
  gap: 10px;
  font-weight: 650;
  color: var(--af-ink);
  font-size: 13px;
}

.d-title .muted {
  font-weight: 400;
  font-size: 11.5px;
  color: var(--af-ink-2);
}

.d-grid {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: 268px minmax(0, 1fr);
  gap: 12px;
  align-items: stretch;
}

.d-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  overflow-y: auto;
  min-height: 0;
  padding: 8px;
  border: 1px solid var(--af-border);
  border-radius: var(--af-radius);
  background: var(--af-surface);
}

.d-item {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 9px 10px;
  border: 1px solid transparent;
  border-radius: var(--af-radius-sm);
  background: transparent;
  text-align: left;
  cursor: pointer;
  font-size: 12px;
  color: var(--af-ink-2);
}

.d-item:hover {
  background: var(--af-surface-2);
}

.d-item.active {
  border-color: var(--af-brand);
  background: var(--af-brand-soft);
}

.d-date {
  font-weight: 600;
  color: var(--af-ink);
}

.d-fact {
  font-size: 11px;
  line-height: 1.5;
  color: var(--af-ink-2);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.d-empty,
.d-empty-body {
  padding: 14px;
  font-size: 12px;
  line-height: 1.8;
  color: var(--af-ink-2);
}

.d-empty code {
  font-size: 11px;
}

.d-body {
  min-height: 0;
  overflow-y: auto;
  padding: 16px 20px;
  border: 1px solid var(--af-border);
  border-radius: var(--af-radius);
  background: var(--af-surface);
}

@media (max-width: 900px) {
  .d-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .d-list {
    max-height: 180px;
  }
}
</style>
