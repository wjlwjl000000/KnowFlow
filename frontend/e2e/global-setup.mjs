import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'

const port = Number(process.env.PORT || 5173)
const url = `http://localhost:${port}`

async function isServerUp() {
  try {
    const response = await fetch(url)
    return response.ok
  } catch {
    return false
  }
}

async function waitForServer() {
  const deadline = Date.now() + 30_000
  while (Date.now() < deadline) {
    if (await isServerUp()) {
      return
    }
    await new Promise((resolve) => setTimeout(resolve, 250))
  }
  throw new Error(`Timed out waiting for ${url}`)
}

export default async function globalSetup() {
  if (await isServerUp()) {
    return
  }

  const serverPath = fileURLToPath(new URL('./serve-dist.mjs', import.meta.url))
  const child = spawn(process.execPath, [serverPath], {
    env: { ...process.env, PORT: String(port) },
    stdio: 'ignore',
    windowsHide: true,
  })

  await waitForServer()

  return async () => {
    if (!child.killed) {
      child.kill()
    }
  }
}
