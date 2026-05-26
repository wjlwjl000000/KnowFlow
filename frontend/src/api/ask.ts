/** Ask API client — POST /api/ask and SSE event streaming. */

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
  response_type: string
  answer: string
  citations: Citation[]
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

/** Submit a question and get back a request_id. */
export async function postAsk(question: string): Promise<AskResponse> {
  const resp = await fetch('/api/ask', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question }),
  })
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
      const response = await fetch(`/api/ask/${requestId}/events`, {
        signal: controller.signal,
      })

      if (!response.ok) {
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
      if (!reader) return

      const decoder = new TextDecoder()
      let buffer = ''

      while (true) {
        const { done, value } = await reader.read()
        if (done) break

        buffer += decoder.decode(value, { stream: true })

        // Parse complete SSE events from the buffer
        const lines = buffer.split('\n')
        // Keep the last (potentially incomplete) line in the buffer
        buffer = lines.pop() ?? ''

        let currentEvent = ''
        for (const line of lines) {
          if (line.startsWith('event: ')) {
            currentEvent = line.slice(7).trim()
          } else if (line.startsWith('data: ')) {
            try {
              const data: unknown = JSON.parse(line.slice(6))
              switch (currentEvent) {
                case 'status':
                  handlers.onStatus?.(data as StatusEvent)
                  break
                case 'trace':
                  handlers.onTrace?.(data as TraceEvent)
                  break
                case 'result':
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
