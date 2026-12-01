import { expect, test, type Response } from "@playwright/test"

import { resetE2eProject } from "./projectIsolation"

/**
 * Long enough for two of the editor's polls (one every 250 ms), so it asks about a preview
 * the server has settled. A longer interval fails the test on its `idle` expectation.
 */
const HELD_BACK_MS = 600

function isProgressPoll(response: Response): boolean {
  return new URL(response.url()).pathname.startsWith("/api/pipeline/preview/progress/")
}

test.describe("preview progress", () => {
  test.beforeEach(() => {
    resetE2eProject()
  })

  test("a poll that finds its preview settled is answered idle, and nothing is written to the console", async ({ page }) => {
    const consoleErrors: string[] = []
    page.on("console", (message) => {
      if (message.type() === "error") consoleErrors.push(message.text())
    })
    const polls: Promise<{ status: number; phase: unknown }>[] = []
    page.on("response", (response) => {
      if (!isProgressPoll(response)) return
      polls.push(
        response.json().then(
          (body: { phase?: unknown }) => ({ status: response.status(), phase: body.phase }),
          () => ({ status: response.status(), phase: undefined }),
        ),
      )
    })
    // The server settles the preview as it answers; the answer reaches the editor late,
    // as it does over a slow connection, so the polls in between ask about a settled preview.
    await page.route("**/api/pipeline/preview", async (route) => {
      const response = await route.fetch()
      await new Promise((resolve) => setTimeout(resolve, HELD_BACK_MS))
      await route.fulfill({ response })
    })

    await page.goto("/")
    await page.getByRole("button", { name: /enriched/i }).click()
    await expect(page.getByTestId("data-preview-scroll")).toBeVisible()

    const answers = await Promise.all(polls)
    expect(answers.map((answer) => answer.status)).toEqual(answers.map(() => 200))
    expect(consoleErrors).toEqual([])
    // The case was met: a poll did find the preview settled.
    expect(answers.map((answer) => answer.phase)).toContain("idle")
  })
})
