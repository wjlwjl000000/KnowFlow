import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/vue'
import userEvent from '@testing-library/user-event'
import { nextTick } from 'vue'
import App from './App.vue'
import { postAsk, streamEvents } from './api/ask'
import type { EventHandlers, StatusEvent, TraceEvent, ResultEvent } from './api/ask'

vi.mock('./api/ask')
vi.mock('./api/auth', () => ({
  isAuthenticated: () => true,
  logout: async () => {},
  getAccessToken: () => 'fake-token',
  getRefreshToken: () => null,
  clearTokens: () => {},
  tryRefresh: () => Promise.resolve(false),
}))

let capturedHandlers: EventHandlers | null = null

beforeEach(() => {
  vi.clearAllMocks()
  capturedHandlers = null

  vi.mocked(postAsk).mockResolvedValue({
    request_id: 'test-1',
    request_status: 'running',
  })

  vi.mocked(streamEvents).mockImplementation(
    (_requestId: string, handlers: EventHandlers) => {
      capturedHandlers = handlers
      return new AbortController()
    }
  )
})

const groundedResult: ResultEvent = {
  request_id: 'test-1',
  request_status: 'completed',
  mode: 'runtime_rag',
  response_type: 'grounded_answer',
  answer:
    '根据《差旅报销制度》，员工出差需提前填写《出差申请表》，经部门负责人审批后，报销时需提供交通票据、住宿发票及出差申请表。',
  citations: [
    {
      doc_id: 'doc-001',
      title: '差旅报销制度',
      source_path: '/policies/travel.md',
      quote: '员工出差需提前填写《出差申请表》',
    },
    {
      doc_id: 'doc-002',
      title: '财务报销流程',
      source_path: '/policies/finance.md',
      quote: '报销时需提供交通票据、住宿发票',
    },
  ],
  total_tokens: 520,
  latency_ms: 1234,
}

/** Fire a handler and wait for Vue to flush reactive updates. */
async function fireEvent(fn: () => void) {
  fn()
  await nextTick()
}

describe('App', () => {
  it('submits a question and renders a grounded answer with citations', async () => {
    render(App)

    const input = screen.getByLabelText('问题')
    await userEvent.type(input, '差旅报销需要什么材料？')

    const button = screen.getByRole('button', { name: '提问' })
    await userEvent.click(button)

    // postAsk should have been called with mode
    expect(postAsk).toHaveBeenCalledWith('差旅报销需要什么材料？', 'runtime_rag')

    // streamEvents should have been called
    await waitFor(() => {
      expect(streamEvents).toHaveBeenCalled()
    })

    // Simulate SSE events
    await fireEvent(() => {
      capturedHandlers?.onStatus?.({
        request_id: 'test-1',
        request_status: 'running',
        stage: 'retrieving',
      } as StatusEvent)
    })

    await fireEvent(() => {
      capturedHandlers?.onResult?.(groundedResult)
    })

    // Response type label should appear
    expect(await screen.findByText('已有依据')).toBeVisible()

    // Citation title should appear
    expect(screen.getByText('差旅报销制度')).toBeVisible()
  })

  it('shows trace link only after the SSE trace event', async () => {
    render(App)

    const input = screen.getByLabelText('问题')
    await userEvent.type(input, 'test question')
    await userEvent.click(screen.getByRole('button', { name: '提问' }))

    await waitFor(() => {
      expect(streamEvents).toHaveBeenCalled()
    })

    // Before trace event, link should not exist
    expect(screen.queryByText('在 Phoenix 中查看 Trace')).not.toBeInTheDocument()

    // Fire trace event
    await fireEvent(() => {
      capturedHandlers?.onTrace?.({
        request_id: 'test-1',
        trace_url: 'http://localhost:6006/redirects/traces/test-trace',
      } as TraceEvent)
    })

    // Now the trace link should appear
    expect(await screen.findByText('在 Phoenix 中查看 Trace')).toBeVisible()
  })

  it('disables the submit button while a request is running', async () => {
    render(App)

    const input = screen.getByLabelText('问题')
    await userEvent.type(input, 'test question')
    await userEvent.click(screen.getByRole('button', { name: '提问' }))

    await waitFor(() => {
      expect(streamEvents).toHaveBeenCalled()
    })

    // Button should be disabled while running
    const button = screen.getByRole('button', { name: '提问' })
    expect(button).toBeDisabled()
  })

  it('shows stage text during execution', async () => {
    render(App)

    await userEvent.type(screen.getByLabelText('问题'), 'test question')
    await userEvent.click(screen.getByRole('button', { name: '提问' }))

    await waitFor(() => {
      expect(streamEvents).toHaveBeenCalled()
    })

    await fireEvent(() => {
      capturedHandlers?.onStatus?.({
        request_id: 'test-1',
        request_status: 'running',
        stage: 'retrieving',
      } as StatusEvent)
    })

    expect(await screen.findByText('检索中')).toBeVisible()
  })

  it('shows partial_evidence status text', async () => {
    render(App)

    await userEvent.type(screen.getByLabelText('问题'), 'test question')
    await userEvent.click(screen.getByRole('button', { name: '提问' }))

    await waitFor(() => {
      expect(streamEvents).toHaveBeenCalled()
    })

    await fireEvent(() => {
      capturedHandlers?.onResult?.({
        request_id: 'test-1',
        request_status: 'completed',
        mode: 'runtime_rag',
        response_type: 'partial_evidence',
        answer: '部分参考信息...',
        citations: [],
        total_tokens: 100,
        latency_ms: 500,
      } as ResultEvent)
    })

    expect(await screen.findByText('部分依据')).toBeVisible()
  })

  it('shows no_evidence status text', async () => {
    render(App)

    await userEvent.type(screen.getByLabelText('问题'), 'test question')
    await userEvent.click(screen.getByRole('button', { name: '提问' }))

    await waitFor(() => {
      expect(streamEvents).toHaveBeenCalled()
    })

    await fireEvent(() => {
      capturedHandlers?.onResult?.({
        request_id: 'test-1',
        request_status: 'completed',
        mode: 'runtime_rag',
        response_type: 'no_evidence',
        answer: '',
        citations: [],
        total_tokens: 50,
        latency_ms: 300,
      } as ResultEvent)
    })

    expect(await screen.findByText('无依据')).toBeVisible()
  })
})
