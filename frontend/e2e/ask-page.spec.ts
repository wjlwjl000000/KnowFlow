import { test, expect } from '@playwright/test'

const VIEWPORTS = {
  mobile: { width: 375, height: 812 },
  desktop: { width: 1440, height: 1024 },
} as const

// SSE events to feed back after POST /api/ask
const SSE_EVENTS = [
  'event: status\ndata: {"request_id":"e2e-1","request_status":"running","stage":"retrieving"}\n\n',
  'event: status\ndata: {"request_id":"e2e-1","request_status":"running","stage":"generating"}\n\n',
  'event: trace\ndata: {"request_id":"e2e-1","trace_url":"http://localhost:6006/projects/knowflow/traces/e2e-trace"}\n\n',
  'event: result\ndata: {"request_id":"e2e-1","request_status":"completed","response_type":"grounded_answer","answer":"根据《差旅报销制度》，员工出差需提前填写出差申请表。","citations":[{"doc_id":"doc-001","title":"差旅报销制度","source_path":"/policies/travel.md","quote":"员工出差需提前填写出差申请表。"}],"total_tokens":420,"latency_ms":1100}\n\n',
]

test.afterEach(async ({ page }) => {
  await page.close()
})

async function setupApiMocks(page: import('@playwright/test').Page) {
  // Mock POST /api/ask
  await page.route('**/api/ask', async (route, request) => {
    if (request.method() === 'POST') {
      await route.fulfill({
        status: 202,
        contentType: 'application/json',
        body: JSON.stringify({
          request_id: 'e2e-1',
          request_status: 'running',
        }),
      })
    } else {
      await route.continue()
    }
  })

  // Mock GET /api/ask/*/events as SSE stream
  await page.route('**/api/ask/*/events', async (route) => {
    const body = SSE_EVENTS.join('')
    await route.fulfill({
      status: 200,
      contentType: 'text/event-stream',
      body,
    })
  })
}

/** Fill the question input and wait for the submit button to become enabled. */
async function fillQuestion(page: import('@playwright/test').Page, text: string) {
  const input = page.locator('#question-input')
  await input.fill(text)
  // Wait for Vue reactivity to enable the button
  const button = page.locator('button:has-text("提问")')
  await expect(button).toBeEnabled({ timeout: 5000 })
}

async function openApp(page: import('@playwright/test').Page) {
  await page.goto('/', { waitUntil: 'domcontentloaded' })
}

for (const [name, viewport] of Object.entries(VIEWPORTS)) {
  test.describe(`Ask page at ${name} (${viewport.width}x${viewport.height})`, () => {
    test.use({ viewport })

    test('no horizontal overflow', async ({ page }) => {
      await setupApiMocks(page)
      await openApp(page)

      await fillQuestion(page, '差旅报销需要什么材料？')
      await page.click('button:has-text("提问")')

      // Wait for the answer to appear
      await expect(page.getByText('已有依据')).toBeVisible({ timeout: 10000 })

      // Check that the main content does not overflow
      const windowWidth = await page.evaluate(() => window.innerWidth)
      const mainContent = page.locator('.main-content')
      const mainBox = await mainContent.boundingBox()
      expect(mainBox).not.toBeNull()
      if (mainBox) {
        expect(mainBox.x + mainBox.width).toBeLessThanOrEqual(windowWidth + 1)
      }
    })

    test('status, answer, and citations do not overlap', async ({ page }) => {
      await setupApiMocks(page)
      await openApp(page)

      await fillQuestion(page, '差旅报销需要什么材料？')
      await page.click('button:has-text("提问")')

      await expect(page.getByText('已有依据')).toBeVisible({ timeout: 10000 })

      // Get bounding boxes for all major sections
      const statusBox = await page.locator('.request-status').boundingBox()
      const answerBox = await page.locator('.answer-panel').boundingBox()
      const citationBox = await page.locator('.citation-list').boundingBox()

      // All should exist
      expect(statusBox).not.toBeNull()
      expect(answerBox).not.toBeNull()
      expect(citationBox).not.toBeNull()

      if (statusBox && answerBox && citationBox) {
        // Status should be above answer
        expect(statusBox.y + statusBox.height).toBeLessThanOrEqual(
          answerBox.y + 1
        )
        // Answer should be above citations
        expect(answerBox.y + answerBox.height).toBeLessThanOrEqual(
          citationBox.y + 1
        )
      }
    })

    test('trace link appears after submission', async ({ page }) => {
      await setupApiMocks(page)
      await openApp(page)

      // Before submitting, no trace link
      await expect(
        page.getByText('在 Phoenix 中查看 Trace')
      ).not.toBeVisible()

      await fillQuestion(page, 'test')
      await page.click('button:has-text("提问")')

      // After SSE trace event, link should appear
      await expect(
        page.getByText('在 Phoenix 中查看 Trace')
      ).toBeVisible({ timeout: 10000 })

      // Verify link href
      const traceLink = page.getByText('在 Phoenix 中查看 Trace')
      const href = await traceLink.getAttribute('href')
      expect(href).toContain('localhost:6006')
    })

    test('submit button is disabled while running', async ({ page }) => {
      // Use an SSE mock that never completes (keeps status as running)
      await page.route('**/api/ask', async (route, request) => {
        if (request.method() === 'POST') {
          await route.fulfill({
            status: 202,
            contentType: 'application/json',
            body: JSON.stringify({
              request_id: 'e2e-2',
              request_status: 'running',
            }),
          })
        } else {
          await route.continue()
        }
      })

      // SSE that only sends status events, never completes — delay response
      await page.route('**/api/ask/*/events', async (route) => {
        await route.fulfill({
          status: 200,
          contentType: 'text/event-stream',
          body: 'event: status\ndata: {"request_id":"e2e-2","request_status":"running","stage":"retrieving"}\n\n',
        })
      })

      await openApp(page)
      await fillQuestion(page, 'test')
      await page.click('button:has-text("提问")')

      // Button should be disabled after click
      const button = page.locator('button:has-text("提问")')
      await expect(button).toBeDisabled({ timeout: 5000 })
    })
  })
}
