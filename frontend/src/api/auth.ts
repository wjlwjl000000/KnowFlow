/** Auth API — 登录 / 注册 / 登出 */

export interface AuthResponse {
  accessToken: string
  refreshToken: string
  tokenType: string
  expiresIn: number
}

const TOKEN_KEY = 'knowflow_access_token'
const REFRESH_KEY = 'knowflow_refresh_token'

export function getAccessToken(): string | null {
  return localStorage.getItem(TOKEN_KEY)
}

export function getRefreshToken(): string | null {
  return localStorage.getItem(REFRESH_KEY)
}

function saveTokens(access: string, refresh: string) {
  localStorage.setItem(TOKEN_KEY, access)
  localStorage.setItem(REFRESH_KEY, refresh)
}

export function clearTokens() {
  localStorage.removeItem(TOKEN_KEY)
  localStorage.removeItem(REFRESH_KEY)
}

export async function login(username: string, password: string): Promise<AuthResponse> {
  const resp = await fetch('/api/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  })
  if (!resp.ok) {
    const err = await resp.json().catch(() => ({ message: resp.statusText }))
    throw new Error(err.message || '登录失败')
  }
  const data: AuthResponse = await resp.json()
  saveTokens(data.accessToken, data.refreshToken)
  return data
}

export async function register(username: string, password: string): Promise<AuthResponse> {
  const resp = await fetch('/api/auth/register', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  })
  if (!resp.ok) {
    const err = await resp.json().catch(() => ({ message: resp.statusText }))
    throw new Error(err.message || '注册失败')
  }
  const data: AuthResponse = await resp.json()
  saveTokens(data.accessToken, data.refreshToken)
  return data
}

export async function logout(): Promise<void> {
  const accessToken = getAccessToken()
  const refreshToken = getRefreshToken()
  clearTokens()

  if (accessToken) {
    fetch('/api/auth/logout', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Authorization': `Bearer ${accessToken}`,
      },
      body: JSON.stringify({ refreshToken }),
    }).catch(() => { /* 登出通知尽力而为 */ })
  }
}

export function isAuthenticated(): boolean {
  return getAccessToken() !== null
}

/**
 * 尝试用 refresh token 换取新的 access token。
 * 成功返回 true，失败返回 false（需重新登录）。
 */
export async function tryRefresh(): Promise<boolean> {
  const refreshToken = getRefreshToken()
  if (!refreshToken) return false

  try {
    const resp = await fetch('/api/auth/refresh', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refreshToken }),
    })
    if (!resp.ok) {
      clearTokens()
      return false
    }
    const data: AuthResponse = await resp.json()
    saveTokens(data.accessToken, data.refreshToken)
    return true
  } catch {
    clearTokens()
    return false
  }
}
