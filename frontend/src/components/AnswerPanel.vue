<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{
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
</script>

<template>
  <div v-if="responseType" class="answer-panel">
    <div class="answer-meta">
      <span class="response-type-badge" :class="typeClass">
        {{ typeLabel }}
      </span>
      <span v-if="totalTokens > 0" class="meta-item">
        Token: {{ totalTokens }}
      </span>
      <span v-if="latencyMs > 0" class="meta-item">
        延迟: {{ latencyMs }}ms
      </span>
    </div>
    <div v-if="answer" class="answer-text">
      {{ answer }}
    </div>
    <div v-else-if="responseType === 'no_evidence'" class="answer-empty">
      未找到相关信息来回答此问题。
    </div>
  </div>
</template>
