<script setup lang="ts">
import { ref } from 'vue'

defineProps<{
  disabled: boolean
}>()

const emit = defineEmits<{
  submit: [question: string]
}>()

const question = ref('')

function handleSubmit() {
  const trimmed = question.value.trim()
  if (!trimmed) return
  emit('submit', trimmed)
  question.value = ''
}
</script>

<template>
  <form class="question-composer" @submit.prevent="handleSubmit">
    <label class="question-label" for="question-input">问题</label>
    <input
      id="question-input"
      v-model="question"
      type="text"
      class="question-input"
      placeholder="请输入您的问题..."
      :disabled="disabled"
    />
    <button
      type="submit"
      class="submit-button"
      :disabled="disabled || !question.trim()"
    >
      提问
    </button>
  </form>
</template>
