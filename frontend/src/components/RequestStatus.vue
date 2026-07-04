<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{
  status: string | null
  stage: string | null
  mode: string
  errorMessage: string | null
}>()

const stageLabels: Record<string, string> = {
  queued: '排队中',
  retrieving: '检索中',
  selecting_context: '筛选上下文',
  building_prompt: '构建提示词',
  generating: '生成回答中',
  researching: 'Agent 研究中',
  synthesizing: '综合生成中',
}

const modeLabels: Record<string, string> = {
  runtime_rag: '单线检索',
  agentic_rag: 'Agent 研究',
}

const displayText = computed(() => {
  if (props.status === 'failed') {
    return props.errorMessage || '请求处理失败'
  }
  if (props.status === 'completed') {
    const label = modeLabels[props.mode] || props.mode
    return `处理完成 · ${label}`
  }
  if (props.stage) {
    return stageLabels[props.stage] || props.stage
  }
  // 刚提交、尚未收到 stage 事件时
  if (props.status === 'running') {
    const label = modeLabels[props.mode] || props.mode
    return `${label} — 正在处理...`
  }
  return null
})

const statusClass = computed(() => {
  if (props.status === 'failed') return 'status-error'
  if (props.status === 'completed') return 'status-completed'
  return 'status-running'
})
</script>

<template>
  <div
    v-if="displayText"
    class="request-status"
    :class="statusClass"
    aria-live="polite"
    role="status"
  >
    <span v-if="status === 'running'" class="spinner" aria-hidden="true" />
    {{ displayText }}
  </div>
</template>
