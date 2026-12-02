import { UNAUTHORIZED_EVENT } from './client'
import type { AiSection, AiToolCall, AiTurn } from '@/types'

export interface AiStreamMeta {
  model?: string
  /** 本次材料的字数（不是回答字数，回答长度看 `reply_chars`） */
  chars?: number
  sections?: AiSection[]
  reply_chars?: number
  elapsed?: number
  error?: string
}

/**
 * 逐段流式对话。
 *
 * 为什么不用 `api` 里那层 axios：它的 XHR 适配器拿不到增量响应，只能等整段
 * 回来，一次分析十几秒里页面一动不动，与「卡死」没有区别。这里直接用 fetch
 * 读 `text/event-stream`，每来一段就交给调用方渲染。
 */
export async function aiChatStream(
  payload: { messages: AiTurn[]; scopes: string[] },
  onDelta: (text: string) => void,
  signal?: AbortSignal,
  onPing?: () => void,
  onTool?: (call: AiToolCall) => void,
): Promise<AiStreamMeta> {
  const res = await fetch('/api/v1/ai/stream', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    credentials: 'include',
    body: JSON.stringify(payload),
    signal,
  })
  if (res.status === 401) {
    window.dispatchEvent(new CustomEvent(UNAUTHORIZED_EVENT))
    throw new Error('登录已过期')
  }
  if (!res.ok || !res.body) {
    throw new Error(`分析请求失败（${res.status}）`)
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let meta: AiStreamMeta = {}
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    // SSE 以空行分隔事件；最后一段可能不完整，留在 buffer 里等下一次
    const blocks = buffer.split('\n\n')
    buffer = blocks.pop() ?? ''
    for (const block of blocks) {
      // `:` 开头是 SSE 注释行：服务端在等模型时每 10 秒发一条，
      // 用来区分「还在等」和「连接已经断了」
      if (block.startsWith(':')) {
        onPing?.()
        continue
      }
      let event = 'message'
      let data = ''
      for (const line of block.split('\n')) {
        if (line.startsWith('event:')) event = line.slice(6).trim()
        else if (line.startsWith('data:')) data += line.slice(5).trim()
      }
      if (!data) continue
      const got = JSON.parse(data) as Record<string, unknown>
      if (event === 'meta' || event === 'done') meta = { ...meta, ...got } as AiStreamMeta
      else if (event === 'error') meta.error = String(got.error ?? '模型调用失败')
      else if (event === 'tool') onTool?.(got as unknown as AiToolCall)
      else if (typeof got.delta === 'string') onDelta(got.delta)
    }
  }
  return meta
}
