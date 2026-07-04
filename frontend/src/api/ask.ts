/** Ask API client — POST /api/ask and SSE event streaming. */

import { clearTokens, getAccessToken, tryRefresh } from './auth'

export interface AskResponse {
  request_id: string
  request_status: string
}

export interface StatusEvent {
  request_id: string
  request_status: string
  stage: string
}

export interface TraceEvent {
  request_id: string
  trace_url: string
}

export interface Citation {
  doc_id: string
  title: string
  source_path: string
  quote: string
}

export interface ResultEvent {
  request_id: string
  request_status: string
  mode: string
  response_type: string
  answer: string
  citations: Citation[]
  unanswerable?: string | null
  sources?: string[] | null
  total_tokens: number
  latency_ms: number
}

export interface ErrorEvent {
  request_id: string
  request_status: string
  error_type: string
  message: string
  stage: string
  retryable: boolean
}

export interface EventHandlers {
  onStatus?: (e: StatusEvent) => void
  onTrace?: (e: TraceEvent) => void
  onResult?: (e: ResultEvent) => void
  onError?: (e: ErrorEvent) => void
}

/** 构建带 Authorization 的请求头 */
function authHeaders(): Record<string, string> {
  const token = getAccessToken()
  return token
    ? { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` }
    : { 'Content-Type': 'application/json' }
}

/**
 * 401 处理：尝试 refresh → 成功则重试，失败则清除 token 并抛 auth_error。
 * 调用方捕获后应回到登录状态。
 */
async function handle401(fn: () => Promise<Response>): Promise<Response> {
  const resp = await fn()
  if (resp.status !== 401) return resp

  const refreshed = await tryRefresh()
  if (!refreshed) {
    clearTokens()
    throw new Error('auth_error')
  }
  // 重试一次
  return fn()
}

/** Submit a question and get back a request_id. */
export async function postAsk(question: string, mode: string = 'runtime_rag'): Promise<AskResponse> {
  const resp = await handle401(() =>
    fetch('/api/ask', {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify({ question, mode }),
    })
  )
  if (!resp.ok) {
    throw new Error(`Ask API error: ${resp.status}`)
  }
  return resp.json() as Promise<AskResponse>
}

/**
 * Connect to the SSE event stream for a request.
 * Returns an AbortController that can be used to cancel the stream.
 */
export function streamEvents(
  requestId: string,
  handlers: EventHandlers
): AbortController {
  const controller = new AbortController()

  void (async () => {
    try {
      const token = getAccessToken()
      const headers: Record<string, string> = {
        'Accept': 'text/event-stream',
      }
      if (token) headers['Authorization'] = `Bearer ${token}`

      console.log('[SSE] opening stream for', requestId)
      const response = await fetch(`/api/ask/${requestId}/events`, {
        signal: controller.signal,
        headers,
      })

      console.log('[SSE] response:', response.status, response.headers.get('content-type'))

      if (!response.ok) {
        console.log('[SSE] non-ok response, firing onError')
        handlers.onError?.({
          request_id: requestId,
          request_status: 'failed',
          error_type: 'internal_error',
          message: `HTTP ${response.status}`,
          stage: '',
          retryable: false,
        })
        return
      }

      const reader = response.body?.getReader()
      if (!reader) {
        console.log('[SSE] response.body is null — cannot read stream')
        return
      }
      console.log('[SSE] reader obtained, starting read loop')

      const decoder = new TextDecoder()
      let buffer = ''
      let currentEvent = ''

      while (true) {
        const { done, value } = await reader.read()
        console.log('[SSE] chunk read:', done, value ? value.length : 0, 'bytes')
        if (done) break

        buffer += decoder.decode(value, { stream: true })

        // Parse complete SSE events from the buffer
        const lines = buffer.split('\n')
        // Keep the last (potentially incomplete) line in the buffer
        buffer = lines.pop() ?? ''

        for (const line of lines) {
          if (line.startsWith('event: ')) {
            currentEvent = line.slice(7).trim()
          } else if (line.startsWith('data: ')) {
            try {
              const data: unknown = JSON.parse(line.slice(6))
              console.log('[SSE] event:', currentEvent, '| keys:', Object.keys(data as object).join(','), '| status:', (data as any).request_status)
              switch (currentEvent) {
                case 'status':
                  handlers.onStatus?.(data as StatusEvent)
                  break
                case 'trace':
                  handlers.onTrace?.(data as TraceEvent)
                  break
                case 'result':
                  console.log('[SSE] calling onResult with answer length:', (data as any).answer?.length)
                  handlers.onResult?.(data as ResultEvent)
                  break
                case 'error':
                  handlers.onError?.(data as ErrorEvent)
                  break
              }
            } catch {
              // Skip unparseable data lines
            }
          }
        }
      }
    } catch (err: unknown) {
      if (err instanceof DOMException && err.name === 'AbortError') {
        return
      }
      const message = err instanceof Error ? err.message : 'Unknown error'
      handlers.onError?.({
        request_id: requestId,
        request_status: 'failed',
        error_type: 'internal_error',
        message,
        stage: '',
        retryable: false,
      })
    }
  })()

  return controller
}
