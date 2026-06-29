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

const question = ref('')
const requestId = ref<string | null>(null)
const requestStatus = ref<string | null>(null)
const stage = ref<string | null>(null)
const responseType = ref<string | null>(null)
const answer = ref('')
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
  responseType.value = null
  answer.value = ''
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
    const resp = await postAsk(q)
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
        responseType.value = e.response_type
        answer.value = e.answer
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
      <QuestionComposer
        :disabled="isRunning()"
        @submit="handleSubmit"
      />

      <RequestStatus
        :status="requestStatus"
        :stage="stage"
        :error-message="errorMessage"
      />

      <AnswerPanel
        v-if="requestStatus === 'completed' && responseType"
        :response-type="responseType"
        :answer="answer"
        :total-tokens="totalTokens"
        :latency-ms="latencyMs"
      />

      <div
        v-else-if="requestStatus === 'failed' && errorMessage"
        class="error-panel"
      >
        <p class="error-message">{{ errorMessage }}</p>
      </div>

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
</style>
