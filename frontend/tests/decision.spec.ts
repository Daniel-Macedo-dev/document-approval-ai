import AxeBuilder from "@axe-core/playwright"
import { expect, type Page, test } from "@playwright/test"

import type { Case } from "../src/client"
import {
  answers,
  approvedAs,
  changed,
  serveDecisions,
  toApprove,
} from "./answers/cases"

const approve = (page: Page) =>
  page.getByRole("button", { name: "Aprovar", exact: true })
const bar = (page: Page) => page.getByRole("region", { name: "Decisão" })

const open = async (page: Page, answer: Case) => {
  await page.goto(`/cases/${answer.id}`)
  await expect(page.getByRole("heading", { level: 1 })).toContainText(
    answer.document.number!,
  )
}

// A promise, and the function that keeps it
const held = () => {
  let release = () => {}
  const wait = new Promise<void>((resolve) => {
    release = resolve
  })
  return { wait, release }
}

test("The button is there only when the answer allows the approval", async ({
  page,
}) => {
  const now = { answer: toApprove }
  await serveDecisions(page, now, (route) => route.abort())
  await open(page, toApprove)
  await expect(approve(page)).toBeVisible()
  // The account button of every screen is left out, as in document.spec.ts
  const { violations } = await new AxeBuilder({ page })
    .exclude('[data-testid="user-menu"]')
    .analyze()
  expect(
    violations
      .filter((v) => v.impact === "serious" || v.impact === "critical")
      .map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(", ")}`),
  ).toEqual([])

  // An action this screen does not have, on a case that waits for approval
  now.answer = { ...toApprove, allowed_actions: ["reject", "send_back"] }
  await page.reload()
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible()
  await expect(approve(page)).toHaveCount(0)
  await expect(bar(page)).toHaveCount(0)
})

test("One approval sends one request, at once and only once", async ({
  page,
}) => {
  const { wait, release } = held()
  const now = { answer: toApprove }
  const sent = await serveDecisions(page, now, async (route) => {
    await wait
    now.answer = approvedAs("approved")
    await route.fulfill({ json: now.answer })
  })
  await open(page, toApprove)
  // A request kept for later, until the network is back, would not arrive now
  await page.evaluate(() => window.dispatchEvent(new Event("offline")))

  // Two presses before the screen can change
  await approve(page).focus()
  await approve(page).evaluate((button: HTMLElement) => {
    button.click()
    button.click()
  })
  const busy = page.getByRole("button", { name: "Aprovando…" })
  await expect(busy).toBeFocused()
  await page.keyboard.press("Enter")
  await page.keyboard.press("Enter")
  await busy.dblclick({ force: true })
  await page.evaluate(() => window.dispatchEvent(new Event("online")))

  release()
  await expect(page.getByText("Aprovação registrada.")).toBeVisible()
  expect(sent).toEqual([{ action: "approve", seen_fingerprint: "seen-1" }])
})

test("An approved invoice is followed to posted, and the focus stays", async ({
  page,
}) => {
  const now = { answer: toApprove }
  await serveDecisions(page, now, (route) => {
    now.answer = approvedAs("approved")
    return route.fulfill({ json: now.answer })
  })
  await open(page, toApprove)

  await approve(page).press("Enter")
  await expect(
    page.getByRole("status").filter({ hasText: "Aprovação registrada." }),
  ).toBeFocused()
  await expect(approve(page)).toHaveCount(0)
  const title = page.locator("main header")
  await expect(title).toContainText("Aprovado")

  now.answer = approvedAs("posted")
  await expect(title).toContainText("Lançado", { timeout: 10_000 })
  await page.reload()
  await expect(title).toContainText("Lançado")
})

test("Changed data is loaded again, and the next approval is of what it shows", async ({
  page,
}) => {
  const { wait, release } = held()
  const now = { answer: toApprove }
  const sent = await serveDecisions(page, now, async (route, sent) => {
    if (sent.length > 1) return route.fulfill({ json: approvedAs("posted") })
    now.answer = changed
    // The load that follows is held: nothing may be approved until it arrives
    await page.route(`**/api/v1/cases/${toApprove.id}`, async (load) => {
      await wait
      await load.fallback()
    })
    return route.fulfill({
      status: 403,
      json: { code: "data_changed", detail: "Invented" },
    })
  })
  await open(page, toApprove)

  await approve(page).click()
  await expect(bar(page)).toContainText(
    "Os dados mudaram. Confira os novos valores",
  )
  await expect(approve(page)).toHaveCount(0)

  release()
  await expect(bar(page)).toContainText(/6\.000,00/)
  await approve(page).click()
  await expect(page.getByText("Aprovação registrada.")).toBeVisible()
  expect(sent.map((body) => body.seen_fingerprint)).toEqual([
    "seen-1",
    "seen-2",
  ])
})

test("With no answer the case is loaded again before the button comes back", async ({
  page,
}) => {
  let failing = false
  const now = { answer: toApprove }
  const sent = await serveDecisions(page, now, async (route, sent) => {
    // The first gets no answer at all, the second an error that says nothing
    if (sent.length === 1) return route.abort()
    failing = true
    return route.fulfill({ status: 500, body: "Invented failure" })
  })
  await page.route(`**/api/v1/cases/${toApprove.id}`, (route) =>
    failing
      ? route.fulfill({ status: 500, json: { detail: "Invented failure" } })
      : route.fallback(),
  )
  await open(page, toApprove)

  const loaded = page.waitForResponse(
    (response) =>
      response.url().endsWith(toApprove.id) &&
      response.request().method() === "GET",
  )
  await approve(page).click()
  await loaded
  await expect(bar(page)).toContainText("ficou sem resposta")
  await expect(approve(page)).toBeVisible()

  await approve(page).click()
  const retry = bar(page).getByRole("button", { name: "Tentar novamente" })
  await expect(retry).toBeVisible({ timeout: 15_000 })
  await expect(approve(page)).toHaveCount(0)
  failing = false
  await retry.click()
  await expect(approve(page)).toBeVisible()
  expect(sent).toHaveLength(2)
})

test("On a phone the decision bar hides nothing that has the focus or is selected", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 700 })
  const now = {
    answer: {
      ...answers.blocked,
      allowed_actions: ["approve" as const],
    },
  }
  await serveDecisions(page, now, (route) => route.abort())
  await open(page, now.answer)
  await expect(approve(page)).toBeVisible()

  // The bar is in view already: the focus on its button moves nothing
  await approve(page).focus()
  expect(await page.evaluate(() => window.scrollY)).toBe(0)
  await approve(page).blur()

  // How far the element reaches under the bar, in px
  const under = () =>
    page.evaluate(() => {
      const bar = document.querySelector('[aria-label="Decisão"]')!
      const at = document.activeElement!
      if (bar.contains(at) || !at.closest("main")) return 0
      return at.getBoundingClientRect().bottom - bar.getBoundingClientRect().top
    })
  for (let step = 0; step < 25; step++) {
    await page.keyboard.press("Tab")
    expect(await under(), `Tab ${step + 1}`).toBeLessThanOrEqual(0)
  }
  for (let step = 0; step < 15; step++) {
    await page.keyboard.press("Shift+Tab")
    expect(await under(), `Shift+Tab ${step + 1}`).toBeLessThanOrEqual(0)
  }
})
