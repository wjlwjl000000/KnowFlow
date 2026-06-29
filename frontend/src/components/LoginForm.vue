<script setup lang="ts">
import { ref } from 'vue'
import { login, register } from '../api/auth'

const emit = defineEmits<{
  (e: 'authenticated'): void
}>()

const isRegister = ref(false)
const username = ref('')
const password = ref('')
const error = ref('')
const loading = ref(false)

async function handleSubmit() {
  error.value = ''
  if (!username.value || !password.value) {
    error.value = '请输入用户名和密码'
    return
  }
  loading.value = true
  try {
    if (isRegister.value) {
      await register(username.value, password.value)
    } else {
      await login(username.value, password.value)
    }
    emit('authenticated')
  } catch (err: unknown) {
    error.value = err instanceof Error ? err.message : '操作失败'
  } finally {
    loading.value = false
  }
}

function toggleMode() {
  isRegister.value = !isRegister.value
  error.value = ''
}
</script>

<template>
  <div class="login-container">
    <form class="login-form" @submit.prevent="handleSubmit">
      <h2 class="login-title">{{ isRegister ? '注册' : '登录' }}</h2>

      <div v-if="error" class="login-error">{{ error }}</div>

      <input
        v-model="username"
        type="text"
        placeholder="用户名"
        class="login-input"
        autocomplete="username"
        :disabled="loading"
      />
      <input
        v-model="password"
        type="password"
        placeholder="密码"
        class="login-input"
        autocomplete="current-password"
        :disabled="loading"
      />

      <button type="submit" class="login-btn" :disabled="loading">
        {{ loading ? '...' : (isRegister ? '注册' : '登录') }}
      </button>

      <p class="login-toggle">
        {{ isRegister ? '已有账号？' : '没有账号？' }}
        <a href="#" @click.prevent="toggleMode">
          {{ isRegister ? '去登录' : '去注册' }}
        </a>
      </p>
    </form>
  </div>
</template>

<style scoped>
.login-container {
  display: flex;
  justify-content: center;
  align-items: center;
  min-height: 100vh;
  background: #f5f5f5;
}
.login-form {
  background: #fff;
  padding: 2rem;
  border-radius: 8px;
  box-shadow: 0 2px 12px rgba(0,0,0,0.1);
  width: 100%;
  max-width: 360px;
}
.login-title {
  text-align: center;
  margin: 0 0 1.2rem;
  font-size: 1.3rem;
}
.login-error {
  background: #fff0f0;
  color: #c00;
  padding: 0.5rem 0.8rem;
  border-radius: 4px;
  margin-bottom: 0.8rem;
  font-size: 0.9rem;
}
.login-input {
  width: 100%;
  padding: 0.6rem 0.8rem;
  margin-bottom: 0.8rem;
  border: 1px solid #ddd;
  border-radius: 4px;
  font-size: 0.95rem;
  box-sizing: border-box;
}
.login-input:focus {
  outline: none;
  border-color: #4a90d9;
}
.login-btn {
  width: 100%;
  padding: 0.6rem;
  background: #4a90d9;
  color: #fff;
  border: none;
  border-radius: 4px;
  font-size: 1rem;
  cursor: pointer;
}
.login-btn:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}
.login-toggle {
  text-align: center;
  margin: 1rem 0 0;
  font-size: 0.9rem;
  color: #666;
}
.login-toggle a {
  color: #4a90d9;
  text-decoration: none;
}
</style>
