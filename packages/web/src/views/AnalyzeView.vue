<script setup lang="ts">
/**
 * AI 分析：拿经验库和当前数据对话。
 *
 * 这一页只做「提问 → 流式回答 → 继续追问」，不把结论自动落进策略：模型读到的
 * 是拼好的材料，它给的是判断与依据，改参数仍然要走回测和进化那条路。
 *
 * 材料按勾选现拼（`/ai/brief` 可核对原文）——让用户在提问前就能看见模型
 * 到底拿到了什么，比事后猜「它为什么这么说」有用。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api'
import { aiChatStream } from '@/api/ai'
import type { AiBrief, AiStatus, AiToolCall, AiTurn } from '@/types'
import MarkdownDoc from '@/components/MarkdownDoc.vue'
import { useAppStore } from '@/stores/app'

/** 一轮对话：`tools` 是模型在这轮里查过什么，只用于展示，不回传给后端 */
type ChatTurn = AiTurn & { tools?: AiToolCall[] }

const TOOL_LABEL: Record<string, string> = {
  search_stock: '查代码',
  get_quote: '查实时行情',
  get_kline: '查 K 线',
  get_limit_up: '查涨停板',
  get_portfolio: '查持仓',
  get_plans: '查计划卡',
  get_announcements: '查公告',
  search_news: '查资讯',
}

const store = useAppStore()

const SCOPE_FALLBACK = [
  { id: 'market', label: '大盘与行业' },
  { id: 'account', label: '账户与持仓' },
  { id: 'strategy', label: '策略与计划' },
  { id: 'docs', label: '经验库' },
]

const PROMPTS = [
  '今天该不该减仓？',
  '计划卡里哪只最危险？',
  '川润股份现在什么价，还能拿吗？',
  '打板最近的亏损，经验库怎么说？',
  '明天开盘先处理什么？',
]

const status = ref<AiStatus | null>(null)
const brief = ref<AiBrief | null>(null)
const picked = ref<string[]>(SCOPE_FALLBACK.map((s) => s.id))
const turns = ref<ChatTurn[]>([])
const input = ref('')
const sending = ref(false)
const error = ref('')
/** 连接还在（有心跳）但模型 25 秒没吐字：上游排队或卡住 */
const stalled = ref(false)
/** 连心跳都断了：连接已经没了 */
const lost = ref(false)
const showMaterial = ref(false)
const scroller = ref<HTMLElement | null>(null)

let controller: AbortController | null = null
let briefTimer: number | undefined
let beatTimer: number | undefined
let flushTimer: number | undefined
/** 待渲染的增量：模型每秒能吐几十段，逐段改响应式文本会让整段 markdown 反复重排 */
let pending = ''
let beatAt = 0
let deltaAt = 0

const HEARTBEAT_GAP = 25_000
const RENDER_MS = 60

const scopeList = computed(() => status.value?.scopes?.length ? status.value.scopes : SCOPE_FALLBACK)
const pickedLabels = computed(() =>
  scopeList.value.filter((s) => picked.value.includes(s.id)).map((s) => s.label).join(' · '),
)
const canSend = computed(() => !!input.value.trim() && !sending.value && picked.value.length > 0)
const briefSize = computed(() =>
  brief.value ? `${brief.value.chars.toLocaleString()} 字` : '—',
)

function toggleScope(id: string) {
  picked.value = picked.value.includes(id)
    ? picked.value.filter((s) => s !== id)
    : [...picked.value, id]
}

function scrollToEnd() {
  nextTick(() => {
    const el = scroller.value
    if (el) el.scrollTop = el.scrollHeight
  })
}

async function loadBrief() {
  if (!picked.value.length) {
    brief.value = null
    return
  }
  try {
    brief.value = await api.aiBrief(picked.value)
  } catch {
    // 材料拼装失败不拦提问：后端拼的时候会再算一次，失败原因那时会明确报出来
    brief.value = null
  }
}

watch(picked, () => {
  window.clearTimeout(briefTimer)
  briefTimer = window.setTimeout(loadBrief, 300)
}, { deep: true })

async function ask(text?: string) {
  const question = (text ?? input.value).trim()
  if (!question || sending.value) return
  if (!picked.value.length) {
    ElMessage.warning('先勾选至少一项材料')
    return
  }

  error.value = ''
  turns.value.push({ role: 'user', content: question })
  turns.value.push({ role: 'assistant', content: '' })
  const at = turns.value.length - 1
  // 只回传问答本身：`tools` 是本地展示用的轨迹，带给模型既占上下文，
  // 也会让它以为上一轮的工具结果还在（其实每次都是重新查的）
  const history = turns.value.slice(0, at).map((t) => ({ role: t.role, content: t.content }))
  input.value = ''
  sending.value = true
  stalled.value = false
  lost.value = false
  pending = ''
  beatAt = Date.now()
  deltaAt = beatAt
  controller = new AbortController()
  beatTimer = window.setInterval(() => {
    if (!sending.value) return
    const now = Date.now()
    stalled.value = now - deltaAt > HEARTBEAT_GAP
    lost.value = now - beatAt > HEARTBEAT_GAP
  }, 3000)
  scrollToEnd()

  const flush = () => {
    flushTimer = undefined
    if (!pending) return
    turns.value[at].content += pending
    pending = ''
    scrollToEnd()
  }

  try {
    const meta = await aiChatStream(
      { messages: history, scopes: picked.value },
      (delta) => {
        pending += delta
        deltaAt = Date.now()
        stalled.value = false
        if (!flushTimer) flushTimer = window.setTimeout(flush, RENDER_MS)
      },
      controller.signal,
      () => {
        beatAt = Date.now()
        lost.value = false
      },
      (call) => {
        // 工具调用也是「有进展」：查行情那两三秒不该被判成停流
        deltaAt = Date.now()
        stalled.value = false
        const turn = turns.value[at]
        const list = turn.tools ?? (turn.tools = [])
        const hit = list.findIndex((t) => t.id === call.id)
        if (hit >= 0) list[hit] = { ...list[hit], ...call }
        else list.push(call)
        scrollToEnd()
      },
    )
    flush()
    // 半截回答加静默结束，看起来就像「答完了」——报错必须带上，已生成的部分才留着
    if (meta.error) {
      error.value = turns.value[at].content ? `回答中断：${meta.error}` : meta.error
    } else if (!turns.value[at].content) {
      error.value = '模型没有返回内容'
    }
  } catch (e) {
    flush()
    const err = e as Error
    if (err.name === 'AbortError') {
      turns.value[at].content = turns.value[at].content || '（已停止）'
    } else {
      error.value = err.message || '分析请求失败'
    }
  } finally {
    if (flushTimer) {
      window.clearTimeout(flushTimer)
      flushTimer = undefined
    }
    if (beatTimer) {
      window.clearInterval(beatTimer)
      beatTimer = undefined
    }
    sending.value = false
    stalled.value = false
    lost.value = false
    controller = null
    if (!turns.value[at].content) turns.value.splice(at, 1)
    scrollToEnd()
    // 材料条要与「这次回答真正用到的范围」对齐：勾选后立刻发问时，
    // 防抖里的那次 brief 还没回来，显示会停在上一次的范围上
    loadBrief()
  }
}

function stop() {
  controller?.abort()
}

function regenerate() {
  if (sending.value) return
  const lastUser = [...turns.value].reverse().find((t) => t.role === 'user')
  if (!lastUser) return
  while (turns.value.length && turns.value[turns.value.length - 1].role === 'assistant') {
    turns.value.pop()
  }
  if (turns.value.length && turns.value[turns.value.length - 1].role === 'user') {
    turns.value.pop()
  }
  ask(lastUser.content)
}

function reset() {
  if (sending.value) stop()
  turns.value = []
  error.value = ''
}

async function copy(text: string) {
  try {
    await navigator.clipboard.writeText(text)
    ElMessage.success('已复制')
  } catch {
    ElMessage.warning('浏览器不允许写入剪贴板')
  }
}

onMounted(async () => {
  try {
    status.value = await api.aiStatus()
  } catch {
    status.value = null
  }
  await loadBrief()
})

onBeforeUnmount(() => {
  window.clearTimeout(briefTimer)
  window.clearTimeout(flushTimer)
  window.clearInterval(beatTimer)
  controller?.abort()
})
</script>

<template>
  <div class="view ai">
    <aside class="panel side">
      <div class="side-block">
        <div class="side-title">材料</div>
        <div class="scopes">
          <button
            v-for="s in scopeList"
            :key="s.id"
            type="button"
            class="scope"
            :class="{ on: picked.includes(s.id) }"
            @click="toggleScope(s.id)"
          >
            <span class="tick">{{ picked.includes(s.id) ? '✓' : '' }}</span>
            {{ s.label }}
          </button>
        </div>
        <div v-if="brief" class="load">
          <span class="num">{{ briefSize }}</span>
          <span class="load-sub">{{ brief.sections.map((s) => s.label).join(' · ') }}</span>
        </div>
        <button v-else-if="!picked.length" type="button" class="pick-all" @click="picked = SCOPE_FALLBACK.map((s) => s.id)">
          全部选上
        </button>
      </div>

      <div class="side-block prompts">
        <div class="side-title">快捷提问</div>
        <button v-for="p in PROMPTS" :key="p" type="button" class="prompt" @click="ask(p)">
          {{ p }}
        </button>
      </div>

      <div class="side-foot">
        <template v-if="status?.enabled">
          <span class="muted">模型 {{ status.model }}</span>
          <span class="muted">key …{{ status.key_tail }}</span>
        </template>
        <span v-else class="warn">
          未配置模型：在 .env 填 AF_LLM_BASE_URL / AF_LLM_API_KEY 后重启服务
        </span>
        <span v-if="status?.last_error" class="warn" :title="status.last_error_at ?? ''">
          上次失败：{{ status.last_error }}
        </span>
      </div>
    </aside>

    <section class="panel chat">
      <div class="chat-head">
        <div class="chat-title">
          AI 分析
          <span class="muted hide-mobile">结合经验库与当前数据，材料见左栏</span>
        </div>
        <div class="chat-tools">
          <button type="button" class="tool" :disabled="!brief" @click="showMaterial = true">
            材料 {{ briefSize }}
          </button>
          <button type="button" class="tool" :disabled="!turns.length" @click="reset">新对话</button>
        </div>
      </div>

      <div ref="scroller" class="stream">
        <div v-if="!turns.length" class="intro">
          <div class="intro-title">结合经验与数据，问一句</div>
          <p>
            勾选材料后提问：数字来自本地行情库与模拟账户，经验来自
            <code>data/strategy-docs</code> 与复盘《经验》。材料之外它还能自己查实时行情、
            K 线、涨停板、公告与财经资讯——查了什么会显示在回答上方，全程只读。
          </p>
          <div class="intro-chips">
            <button v-for="p in PROMPTS" :key="p" type="button" class="chip-btn" @click="ask(p)">
              {{ p }}
            </button>
          </div>
        </div>

        <div v-for="(m, i) in turns" :key="i" class="row" :class="m.role">
          <div class="avatar">{{ m.role === 'user' ? '我' : 'AI' }}</div>
          <div class="bubble">
            <div v-if="m.tools?.length" class="tools">
              <div
                v-for="t in m.tools"
                :key="t.id"
                class="tool-line"
                :class="{ fail: t.phase === 'done' && t.ok === false }"
              >
                <span class="t-dot" />
                <span class="t-name">{{ TOOL_LABEL[t.name] ?? t.name }}</span>
                <span class="t-detail">{{ t.phase === 'start' ? '查询中…' : (t.summary || '完成') }}</span>
                <span v-if="t.phase === 'done' && t.ms != null" class="t-ms num">{{ t.ms }}ms</span>
              </div>
            </div>
            <MarkdownDoc v-if="m.role === 'assistant' && m.content" :text="m.content" />
            <div v-else-if="m.content" class="plain">{{ m.content }}</div>
            <div v-else-if="!m.tools?.length" class="typing"><i /><i /><i /></div>
            <div v-if="m.role === 'assistant' && m.content && !sending" class="acts">
              <button type="button" @click="copy(m.content)">复制</button>
              <button v-if="i === turns.length - 1" type="button" @click="regenerate">重新生成</button>
            </div>
          </div>
        </div>

        <div v-if="sending && (lost || stalled)" class="stall" :class="{ dead: lost }">
          <template v-if="lost">
            连接已经 25 秒没有心跳，多半是断流了。已生成的内容会保留，点「停止」后可以重新生成。
          </template>
          <template v-else>
            模型已经 25 秒没有输出新内容（可能在上游排队）。连接还在，可以继续等，或停止后重新生成。
          </template>
        </div>

        <div v-if="error" class="err">{{ error }}</div>
      </div>

      <div class="composer">
        <textarea
          v-model="input"
          rows="2"
          placeholder="问点什么，比如「这几只里哪只该先走」（Enter 发送，Shift+Enter 换行）"
          @keydown.enter.exact.prevent="ask()"
        />
        <div class="composer-foot">
          <span class="muted">{{ picked.length ? `材料：${pickedLabels}` : '未选材料，先勾选材料' }}</span>
          <button v-if="sending" type="button" class="btn ghost" @click="stop">停止</button>
          <button v-else type="button" class="btn" :disabled="!canSend" @click="ask()">发送</button>
        </div>
      </div>
    </section>

    <el-drawer
      v-model="showMaterial"
      title="本次材料"
      :size="store.isMobile ? '100%' : 560"
    >
      <pre class="material">{{ brief?.text || '还没有材料' }}</pre>
    </el-drawer>
  </div>
</template>

<style scoped>
.view.ai {
  flex: 1;
  min-height: 0;
  display: flex;
  gap: 12px;
}

/* ---------------------------------------------------------------- 左栏 */
.side {
  flex: 0 0 244px;
  width: 244px;
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 14px;
  overflow-y: auto;
  min-height: 0;
}

.side-block {
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.side-title {
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.04em;
  color: var(--af-ink-3);
  text-transform: uppercase;
}

.scopes {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.scope {
  display: flex;
  align-items: center;
  gap: 8px;
  height: 30px;
  padding: 0 9px;
  border: 1px solid var(--af-border);
  border-radius: var(--af-radius-sm);
  background: var(--af-surface);
  color: var(--af-ink-2);
  font-size: 12px;
  text-align: left;
  cursor: pointer;
}

.scope:hover {
  border-color: var(--af-border-strong);
}

.scope.on {
  border-color: var(--af-brand);
  background: var(--af-brand-soft);
  color: var(--af-brand-ink);
}

.tick {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 14px;
  height: 14px;
  border-radius: 4px;
  border: 1px solid var(--af-border-strong);
  font-size: 10px;
  line-height: 1;
  color: transparent;
}

.scope.on .tick {
  border-color: var(--af-brand);
  background: var(--af-brand);
  color: #fff;
}

.load {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 8px 10px;
  border-radius: var(--af-radius-sm);
  background: var(--af-surface-2);
  font-size: 12px;
  color: var(--af-ink);
}

.load-sub {
  font-size: 11px;
  color: var(--af-ink-3);
  line-height: 1.5;
}

.pick-all {
  align-self: flex-start;
  border: 0;
  background: none;
  padding: 0;
  font-size: 11.5px;
  color: var(--af-brand-ink);
  cursor: pointer;
}

.prompt {
  padding: 7px 9px;
  border: 1px dashed var(--af-border-strong);
  border-radius: var(--af-radius-sm);
  background: transparent;
  color: var(--af-ink-2);
  font-size: 12px;
  line-height: 1.45;
  text-align: left;
  cursor: pointer;
}

.prompt:hover {
  border-style: solid;
  border-color: var(--af-brand);
  color: var(--af-brand-ink);
}

.side-foot {
  margin-top: auto;
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding-top: 10px;
  border-top: 1px solid var(--af-border);
  font-size: 11px;
}

.warn {
  color: var(--af-warn);
  line-height: 1.5;
}

/* ---------------------------------------------------------------- 对话 */
.chat {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.chat-head {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  height: 44px;
  padding: 0 14px;
  border-bottom: 1px solid var(--af-border);
}

.chat-title {
  display: flex;
  align-items: baseline;
  gap: 10px;
  font-size: 13px;
  font-weight: 650;
  color: var(--af-ink);
}

.chat-tools {
  display: flex;
  gap: 8px;
}

.tool {
  height: 26px;
  padding: 0 10px;
  border: 1px solid var(--af-border-strong);
  border-radius: var(--af-radius-xs);
  background: var(--af-surface);
  color: var(--af-ink-2);
  font-size: 11.5px;
  cursor: pointer;
}

.tool:hover:not(:disabled) {
  border-color: var(--af-brand);
  color: var(--af-brand-ink);
}

.tool:disabled {
  opacity: 0.45;
  cursor: default;
}

.stream {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 18px;
}

.intro {
  margin: auto;
  max-width: 520px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  color: var(--af-ink-2);
  font-size: 12.5px;
  line-height: 1.8;
}

.intro-title {
  font-size: 15px;
  font-weight: 650;
  color: var(--af-ink);
}

.intro p {
  margin: 0;
}

.intro code {
  font-size: 11.5px;
  padding: 1px 4px;
  border-radius: 4px;
  background: var(--af-surface-3);
}

.intro-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 4px;
}

.chip-btn {
  padding: 6px 10px;
  border: 1px solid var(--af-border-strong);
  border-radius: 999px;
  background: var(--af-surface);
  color: var(--af-ink-2);
  font-size: 12px;
  cursor: pointer;
}

.chip-btn:hover {
  border-color: var(--af-brand);
  background: var(--af-brand-soft);
  color: var(--af-brand-ink);
}

.row {
  display: flex;
  gap: 10px;
  align-items: flex-start;
}

.row.user {
  flex-direction: row-reverse;
}

.avatar {
  flex: 0 0 auto;
  width: 26px;
  height: 26px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  font-size: 11px;
  font-weight: 600;
  background: var(--af-surface-3);
  color: var(--af-ink-2);
}

.row.assistant .avatar {
  background: var(--af-brand);
  color: #fff;
}

.bubble {
  max-width: min(760px, 82%);
  padding: 10px 13px;
  border-radius: 10px;
  background: var(--af-surface-2);
  border: 1px solid var(--af-border);
  min-width: 0;
}

.row.user .bubble {
  background: var(--af-brand-soft);
  border-color: transparent;
  color: var(--af-ink);
  font-size: 13px;
  line-height: 1.7;
}

.plain {
  white-space: pre-wrap;
  word-break: break-word;
}

.typing {
  display: flex;
  gap: 4px;
  padding: 4px 2px;
}

.typing i {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--af-ink-4);
  animation: blink 1.1s infinite ease-in-out;
}

.typing i:nth-child(2) {
  animation-delay: 0.18s;
}

.typing i:nth-child(3) {
  animation-delay: 0.36s;
}

@keyframes blink {
  0%, 80%, 100% { opacity: 0.25; transform: translateY(0); }
  40% { opacity: 1; transform: translateY(-2px); }
}

.acts {
  display: flex;
  gap: 12px;
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px dashed var(--af-border-strong);
}

.acts button {
  border: 0;
  background: none;
  padding: 0;
  font-size: 11.5px;
  color: var(--af-ink-3);
  cursor: pointer;
}

.acts button:hover {
  color: var(--af-brand-ink);
}

/* 工具调用轨迹：让「它查了什么」可核对，也解释回答里那些材料没有的数字从哪来 */
.tools {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-bottom: 8px;
  padding-bottom: 8px;
  border-bottom: 1px dashed var(--af-border-strong);
}

.tool-line {
  display: flex;
  align-items: baseline;
  gap: 6px;
  font-size: 11.5px;
  color: var(--af-ink-3);
}

.t-dot {
  flex: 0 0 auto;
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--af-brand);
  position: relative;
  top: -2px;
}

.tool-line.fail .t-dot {
  background: var(--af-warn);
}

.t-name {
  flex: 0 0 auto;
  color: var(--af-ink-2);
  font-weight: 500;
}

.t-detail {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.t-ms {
  flex: 0 0 auto;
  margin-left: auto;
  font-size: 10.5px;
  color: var(--af-ink-4);
}

.err {
  align-self: center;
  max-width: 560px;
  padding: 8px 12px;
  border-radius: var(--af-radius-sm);
  background: var(--af-warn-soft);
  color: var(--af-warn);
  font-size: 12px;
  line-height: 1.6;
}

/* 停住时页面上必须有个说法：安静地停在半句话上，看起来就是「坏了」 */
.stall {
  align-self: center;
  max-width: 560px;
  padding: 7px 12px;
  border: 1px dashed var(--af-border-strong);
  border-radius: var(--af-radius-sm);
  background: var(--af-surface-2);
  color: var(--af-ink-3);
  font-size: 11.5px;
  line-height: 1.65;
}

.stall.dead {
  border-color: var(--af-warn);
  color: var(--af-warn);
}

/* ---------------------------------------------------------------- 输入 */
.composer {
  flex: 0 0 auto;
  border-top: 1px solid var(--af-border);
  padding: 10px 12px 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.composer textarea {
  width: 100%;
  resize: none;
  border: 0;
  outline: none;
  background: transparent;
  color: var(--af-ink);
  font-family: inherit;
  font-size: 13px;
  line-height: 1.7;
}

.composer textarea::placeholder {
  color: var(--af-ink-4);
}

.composer-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.btn {
  height: 30px;
  padding: 0 16px;
  border: 0;
  border-radius: var(--af-radius-sm);
  background: var(--af-brand);
  color: #fff;
  font-size: 12.5px;
  font-weight: 500;
  cursor: pointer;
}

.btn:not(.ghost):hover:not(:disabled) {
  background: var(--af-brand-ink);
}

/* 「停止」用的是 ghost：hover 规则不能带上品牌底色，否则按钮在鼠标下变成
   一块深蓝，白色的「停止」两个字也跟着看不见了 */
.btn.ghost:hover:not(:disabled) {
  background: var(--af-surface-3);
  color: var(--af-ink);
}

.btn:disabled {
  opacity: 0.45;
  cursor: default;
}

.btn.ghost {
  background: var(--af-surface-3);
  color: var(--af-ink-2);
}

.material {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
  font-size: 12px;
  line-height: 1.8;
  color: var(--af-ink-2);
}

@media (max-width: 900px) {
  .view.ai {
    flex-direction: column;
  }

  .side {
    flex: 0 0 auto;
    width: auto;
    max-height: none;
    overflow: visible;
    gap: 10px;
    padding: 12px;
  }

  /* 手机上材料条只留勾选与体积：快捷提问在空态里已经有一份，
     再放一遍会把对话区压到不足 400px */
  .scopes {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 6px;
  }

  .side-block.prompts,
  .side-foot {
    display: none;
  }

  .bubble {
    max-width: 88%;
  }
}
</style>
