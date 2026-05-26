<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{
  status: string | null
  stage: string | null
  errorMessage: string | null
}>()

const stageLabels: Record<string, string> = {
  queued: '排队中',
  retrieving: '检索中',
  selecting_context: '筛选上下文',
  building_prompt: '构建提示词',
  generating: '生成回答中',
}

const displayText = computed(() => {
  if (props.status === 'failed') {
    return props.errorMessage || '请求处理失败'
  }
  if (props.status === 'completed') {
    return '处理完成'
  }
  if (props.stage) {
    return stageLabels[props.stage] || props.stage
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
