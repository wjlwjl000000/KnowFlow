<script setup lang="ts">
import { ref, onMounted } from 'vue'
import QuestionComposer from './components/QuestionComposer.vue'
import RequestStatus from './components/RequestStatus.vue'
import AnswerPanel from './components/AnswerPanel.vue'
import CitationList from './components/CitationList.vue'
import LoginForm from './components/LoginForm.vue'
import { postAsk, streamEvents } from './api/ask'
import { isAuthenticated, logout as doLogout } from './api/auth'
import type { Citation, ResultEvent } from './api/ask'

type AskMode = 'runtime_rag' | 'agentic_rag'

const question = ref('')
const mode = ref<AskMode>('runtime_rag')
const requestId = ref<string | null>(null)
const requestStatus = ref<string | null>(null)
const stage = ref<string | null>(null)
const currentMode = ref<AskMode>('runtime_rag')
const responseType = ref<string | null>(null)
const answer = ref('')
const unanswerable = ref<string | null>(null)
const sources = ref<string[] | null>(null)
const citations = ref<Citation[]>([])
const totalTokens = ref(0)
const latencyMs = ref(0)
const traceUrl = ref<string | null>(null)
const errorMessage = ref<string | null>(null)

const authenticated = ref(false)

let abortController: AbortController | null = null

onMounted(() => {
  authenticated.value = isAuthenticated()
})

function onAuthenticated() {
  authenticated.value = true
}

async function onLogout() {
  abortController?.abort()
  await doLogout()
  authenticated.value = false
  resetState()
}

const isRunning = () => requestStatus.value === 'running'

function resetState() {
  requestId.value = null
  requestStatus.value = null
  stage.value = null
  currentMode.value = mode.value
  responseType.value = null
  answer.value = ''
  unanswerable.value = null
  sources.value = null
  citations.value = []
  totalTokens.value = 0
  latencyMs.value = 0
  traceUrl.value = null
  errorMessage.value = null
}

async function handleSubmit(q: string) {
  question.value = q
  resetState()
  errorMessage.value = null

  try {
    const resp = await postAsk(q, mode.value)
    requestId.value = resp.request_id
    requestStatus.value = resp.request_status

    abortController?.abort()
    abortController = streamEvents(resp.request_id, {
      onStatus(e) {
        requestStatus.value = e.request_status
        stage.value = e.stage
      },
      onTrace(e) {
        traceUrl.value = e.trace_url
      },
      onResult(e: ResultEvent) {
        requestStatus.value = e.request_status
        currentMode.value = e.mode as AskMode
        responseType.value = e.response_type || null
        answer.value = e.answer
        unanswerable.value = e.unanswerable || null
        sources.value = e.sources || null
        citations.value = (e.citations as Citation[]) || []
        totalTokens.value = e.total_tokens
        latencyMs.value = e.latency_ms
      },
      onError(e) {
        requestStatus.value = e.request_status
        errorMessage.value = e.message
        stage.value = e.stage
      },
    })
  } catch (err: unknown) {
    const msg = err instanceof Error ? err.message : '请求提交失败'
    if (msg === 'auth_error') {
      authenticated.value = false
    } else {
      requestStatus.value = 'failed'
      errorMessage.value = msg
    }
  }
}
</script>

<template>
  <LoginForm v-if="!authenticated" @authenticated="onAuthenticated" />

  <div v-else class="app-container">
    <header class="top-bar">
      <h1 class="app-title">KnowFlow Ask</h1>
      <button class="logout-btn" @click="onLogout">登出</button>
    </header>

    <main class="main-content">
      <!-- 模式选择器 -->
      <div class="mode-selector" role="radiogroup" aria-label="问答模式">
        <label
          class="mode-option"
          :class="{ active: mode === 'runtime_rag' }"
        >
          <input
            type="radio"
            v-model="mode"
            value="runtime_rag"
            :disabled="isRunning()"
          />
          单线检索
        </label>
        <label
          class="mode-option"
          :class="{ active: mode === 'agentic_rag' }"
        >
          <input
            type="radio"
            v-model="mode"
            value="agentic_rag"
            :disabled="isRunning()"
          />
          Agent 研究
        </label>
      </div>

      <QuestionComposer
        :disabled="isRunning()"
        @submit="handleSubmit"
      />

      <RequestStatus
        :status="requestStatus"
        :stage="stage"
        :mode="currentMode"
        :error-message="errorMessage"
      />

      <AnswerPanel
        v-if="requestStatus === 'completed' && (answer || responseType)"
        :response-type="responseType"
        :mode="currentMode"
        :answer="answer"
        :total-tokens="totalTokens"
        :latency-ms="latencyMs"
      />

      <!-- AgenticRAG: 无法回答的部分 -->
      <div
        v-if="requestStatus === 'completed' && currentMode === 'agentic_rag' && unanswerable"
        class="unanswerable-panel"
      >
        <h3 class="unanswerable-title">无法回答的部分</h3>
        <p class="unanswerable-text">{{ unanswerable }}</p>
      </div>

      <div
        v-if="requestStatus === 'failed' && errorMessage"
        class="error-panel"
      >
        <p class="error-message">{{ errorMessage }}</p>
      </div>

      <!-- 引用来源（runtime_rag 和 agentic_rag 通用） -->
      <CitationList
        v-if="citations.length > 0"
        :citations="citations"
      />

      <div v-if="traceUrl" class="trace-link-container">
        <a :href="traceUrl" target="_blank" rel="noopener noreferrer" class="trace-link">
          在 Phoenix 中查看 Trace
        </a>
      </div>
    </main>
  </div>
</template>

<style scoped>
.app-container {
  max-width: 800px;
  margin: 0 auto;
  padding: 1rem;
}
.top-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 1.5rem;
}
.app-title {
  font-size: 1.2rem;
  margin: 0;
}
.logout-btn {
  padding: 0.3rem 0.8rem;
  background: #f0f0f0;
  border: 1px solid #ccc;
  border-radius: 4px;
  cursor: pointer;
  font-size: 0.85rem;
}
.logout-btn:hover {
  background: #e0e0e0;
}
.main-content {
  display: flex;
  flex-direction: column;
  gap: 1rem;
}
.error-panel {
  background: #fff0f0;
  border: 1px solid #fcc;
  border-radius: 6px;
  padding: 1rem;
}
.error-message {
  color: #c00;
  margin: 0;
}
.trace-link-container {
  text-align: center;
}
.trace-link {
  color: #4a90d9;
  font-size: 0.9rem;
}
.mode-selector {
  display: flex;
  gap: 0.5rem;
}
.mode-option {
  display: flex;
  align-items: center;
  gap: 0.3rem;
  padding: 0.4rem 0.8rem;
  border: 1px solid #ccc;
  border-radius: 6px;
  cursor: pointer;
  font-size: 0.9rem;
  background: #fff;
  transition: border-color 0.15s, background 0.15s;
}
.mode-option.active {
  border-color: #4a90d9;
  background: #eef5ff;
}
.mode-option input[type="radio"] {
  accent-color: #4a90d9;
}
.unanswerable-panel {
  background: #fff8e1;
  border: 1px solid #ffc107;
  border-radius: 6px;
  padding: 1rem;
}
.unanswerable-title {
  margin: 0 0 0.5rem 0;
  font-size: 0.95rem;
  color: #8d6e00;
}
.unanswerable-text {
  margin: 0;
  white-space: pre-wrap;
  line-height: 1.6;
}
</style>
