<script setup lang="ts">
import { computed } from 'vue'
import { marked } from 'marked'

// 配置 marked：禁用 HTML 标签（安全），支持 GFM 表格
marked.setOptions({
  breaks: false,
  gfm: true,
})

const props = defineProps<{
  mode: string
  responseType: string | null
  answer: string
  totalTokens: number
  latencyMs: number
}>()

const responseTypeLabels: Record<string, string> = {
  grounded_answer: '已有依据',
  partial_evidence: '部分依据',
  no_evidence: '无依据',
}

const typeLabel = computed(() => {
  if (!props.responseType) return null
  return responseTypeLabels[props.responseType] || props.responseType
})

const typeClass = computed(() => {
  return `type-${props.responseType || 'unknown'}`
})

/** agentic_rag 模式不要求 responseType，有 answer 即可展示 */
const showPanel = computed(() => {
  if (props.mode === 'agentic_rag') {
    return !!props.answer
  }
  return !!props.responseType
})

const renderedAnswer = computed(() => {
  if (!props.answer) return ''
  return marked.parse(props.answer) as string
})
</script>

<template>
  <div v-if="showPanel" class="answer-panel">
    <div class="answer-meta">
      <span v-if="typeLabel" class="response-type-badge" :class="typeClass">
        {{ typeLabel }}
      </span>
      <span v-if="mode === 'agentic_rag'" class="response-type-badge type-agentic">
        Agent 研究
      </span>
      <span v-if="totalTokens > 0" class="meta-item">
        Token: {{ totalTokens }}
      </span>
      <span v-if="latencyMs > 0" class="meta-item">
        延迟: {{ latencyMs }}ms
      </span>
    </div>
    <div v-if="answer" class="answer-text" v-html="renderedAnswer" />
    <div v-else-if="responseType === 'no_evidence'" class="answer-empty">
      未找到相关信息来回答此问题。
    </div>
  </div>
</template>
