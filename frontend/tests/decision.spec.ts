import AxeBuilder from "@axe-core/playwright"
import { expect, type Page, test } from "@playwright/test"

import type { Case } from "../src/client"
import {
  approvedAs,
  changed,
  decidedAs,
  serveDecisions,
  toApprove,
  toDecide,
  toReview,
} from "./answers/cases"
import { queueUrl, row } from "./answers/queue"

const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true })
const approve = (page: Page) => button(page, "Aprovar")
const bar = (page: Page) => page.getByRole("region", { name: "Decisão" })
const dialog = (page: Page) => page.getByRole("dialog")
const reason = (page: Page) => dialog(page).getByLabel("Motivo")
// The button of the dialog that sends the action
const confirm = (page: Page, action: string) =>
  dialog(page).getByRole("button", { name: action, exact: true })

const sendWith = async (page: Page, action: string, why: string) => {
  await button(page, action).click()
  await reason(page).fill(why)
  await confirm(page, action).click()
}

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

  // The other actions, without the approval
  now.answer = { ...toApprove, allowed_actions: ["reject", "send_back"] }
  await page.reload()
  await expect(button(page, "Rejeitar")).toBeVisible()
  await expect(button(page, "Devolver")).toBeVisible()
  await expect(approve(page)).toHaveCount(0)

  now.answer = { ...toApprove, allowed_actions: [] }
  await page.reload()
  await expect(page.getByRole("heading", { level: 1 })).toContainText("000819")
  await expect(approve(page)).toHaveCount(0)
  await expect(bar(page)).toHaveCount(0)
})

test("A reason is needed, and one confirmation sends one request", async ({
  page,
}) => {
  const { wait, release } = held()
  const now = { answer: toDecide }
  const sent = await serveDecisions(page, now, async (route) => {
    await wait
    now.answer = decidedAs(toDecide, "rejected")
    await route.fulfill({ json: now.answer })
  })
  await open(page, toDecide)

  await button(page, "Rejeitar").click()
  await expect(dialog(page)).toHaveAccessibleName(
    "Rejeitar: Nota fiscal 000819",
  )
  await confirm(page, "Rejeitar").click()
  await expect(dialog(page)).toContainText("O motivo é obrigatório")
  await reason(page).fill("   ")
  await confirm(page, "Rejeitar").click()
  await expect(dialog(page)).toContainText("O motivo é obrigatório")
  await page.keyboard.press("Escape")
  await expect(dialog(page)).toHaveCount(0)
  await expect(button(page, "Rejeitar")).toBeFocused()
  expect(sent).toEqual([])

  await button(page, "Rejeitar").press("Enter")
  await reason(page).fill("  Valor acima do pedido  ")
  await confirm(page, "Rejeitar").dblclick()
  const busy = button(page, "Enviando…")
  await expect(busy).toBeFocused()
  await expect(approve(page)).toHaveAttribute("aria-disabled", "true")
  await busy.press("Enter")
  await expect(dialog(page)).toHaveCount(0)

  release()
  await expect(bar(page)).toContainText("Rejeição registrada.")
  await expect(bar(page).getByRole("button")).toHaveCount(0)
  await expect(bar(page).getByRole("status")).toBeFocused()
  await expect(bar(page)).not.toContainText("Os dados mudaram")
  expect(sent).toEqual([
    {
      action: "reject",
      reason: "Valor acima do pedido",
      seen_fingerprint: "seen-1",
    },
  ])
})

test("Changed data keeps the reason, and the next request is of what is shown", async ({
  page,
}) => {
  const now = { answer: toDecide }
  const sent = await serveDecisions(page, now, (route, sent) => {
    if (sent.length > 1) {
      now.answer = decidedAs(toDecide, "sent_back")
      return route.fulfill({ json: now.answer })
    }
    now.answer = { ...changed, allowed_actions: toDecide.allowed_actions }
    return route.fulfill({
      status: 403,
      json: { code: "data_changed", detail: "Invented" },
    })
  })
  await open(page, toDecide)

  await sendWith(page, "Devolver", "Falta o pedido")
  await expect(bar(page)).toContainText(
    "Os dados mudaram. Confira os novos valores",
  )
  await expect(bar(page)).toContainText(/6\.000,00/)
  await button(page, "Devolver").click()
  await expect(reason(page)).toHaveValue("Falta o pedido")
  await confirm(page, "Devolver").click()
  await expect(bar(page)).toContainText("Devolução registrada.")
  expect(sent.map((body) => [body.reason, body.seen_fingerprint])).toEqual([
    ["Falta o pedido", "seen-1"],
    ["Falta o pedido", "seen-2"],
  ])
})

test("A case that another person decided first offers nothing more", async ({
  page,
}) => {
  const now = { answer: toDecide }
  await serveDecisions(page, now, (route) => {
    now.answer = decidedAs(toDecide, "rejected")
    return route.fulfill({
      status: 403,
      json: { code: "wrong_status", detail: "Invented" },
    })
  })
  await open(page, toDecide)

  await sendWith(page, "Devolver", "Falta o pedido")
  await expect(bar(page)).toContainText("O documento não está mais nesta etapa")
  await expect(page.locator("main header")).toContainText("Rejeitado")
  await expect(bar(page).getByRole("button")).toHaveCount(0)
  await expect(bar(page)).not.toContainText("Os dados mudaram")
})

test("A reviewer passes the case on with a reason", async ({ page }) => {
  const now = { answer: toReview }
  const sent = await serveDecisions(page, now, (route) => {
    now.answer = decidedAs(toReview, "waiting_approval")
    return route.fulfill({ json: now.answer })
  })
  await open(page, toReview)
  await expect(approve(page)).toHaveCount(0)

  await sendWith(page, "Encaminhar ao aprovador", "Conferido com o fornecedor")
  await expect(bar(page)).toContainText(
    "Encaminhamento ao aprovador registrado.",
  )
  await expect(page.locator("main header")).toContainText(
    "Aguardando aprovação",
  )
  await expect(bar(page).getByRole("button")).toHaveCount(0)
  await expect(bar(page)).not.toContainText("Os dados mudaram")
  expect(sent).toEqual([
    {
      action: "pass_to_approver",
      reason: "Conferido com o fornecedor",
      seen_fingerprint: "seen-1",
    },
  ])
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
    if (sent.length > 1) {
      now.answer = approvedAs("posted")
      return route.fulfill({ json: now.answer })
    }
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

  await approve(page).press("Enter")
  await expect(bar(page)).toContainText(
    "Os dados mudaram. Confira os novos valores",
  )
  await expect(approve(page)).toHaveCount(0)

  release()
  await expect(bar(page)).toContainText(/6\.000,00/)
  // The button is back: the focus is on what happened, never on the button
  await expect(bar(page).getByRole("alert")).toBeFocused()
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
  await approve(page).press("Enter")
  await loaded
  await expect(bar(page)).toContainText("ficou sem resposta")
  await expect(approve(page)).toBeVisible()
  await expect(bar(page).getByRole("alert")).toBeFocused()

  await approve(page).press("Enter")
  const retry = bar(page).getByRole("button", { name: "Tentar novamente" })
  await expect(retry).toBeVisible({ timeout: 15_000 })
  await expect(approve(page)).toHaveCount(0)
  failing = false
  await retry.press("Enter")
  await expect(approve(page)).toBeVisible()
  await expect(bar(page).getByRole("alert")).toBeFocused()
  expect(sent).toHaveLength(2)
})

test("A lost answer to an approval that was kept names the status in the bar", async ({
  page,
}) => {
  const now = { answer: toApprove }
  const sent = await serveDecisions(page, now, (route) => {
    now.answer = approvedAs("approved")
    return route.abort()
  })
  await open(page, toApprove)

  await approve(page).click()
  await expect(bar(page)).toContainText("ficou sem resposta")
  await expect(bar(page)).toContainText(
    "Esta é a situação atual do caso: Aprovado.",
  )
  await expect(approve(page)).toHaveCount(0)
  expect(sent).toHaveLength(1)
})

// The middle of the button, where the pointer stays
const middle = async (page: Page) => {
  const box = (await approve(page).boundingBox())!
  return [box.x + box.width / 2, box.y + box.height / 2] as const
}

// One click of the mouse that the browser counts as the first or the second
const click = async (page: Page, clickCount: number) => {
  await page.mouse.down({ clickCount })
  await page.mouse.up({ clickCount })
}

const fingerprints = (sent: { seen_fingerprint: string }[]) =>
  sent.map((body) => body.seen_fingerprint)

test("The second click of a double click approves nothing that changed under it", async ({
  page,
}) => {
  const now = { answer: toApprove }
  const sent = await serveDecisions(page, now, (route, sent) => {
    if (sent.length > 1) {
      now.answer = approvedAs("posted")
      return route.fulfill({ json: now.answer })
    }
    now.answer = changed
    return route.fulfill({
      status: 403,
      json: { code: "data_changed", detail: "Invented" },
    })
  })
  await open(page, toApprove)
  const at = await middle(page)
  await page.mouse.move(...at)

  await click(page, 1)
  const pressed = Date.now()
  await expect(bar(page)).toContainText("Os dados mudaram")
  await expect(bar(page)).toContainText(/6\.000,00/)
  await expect(approve(page)).toBeVisible()
  // The button went and came back under the pointer
  expect(await middle(page)).toEqual(at)
  await page.waitForTimeout(Math.max(0, 200 - (Date.now() - pressed)))
  await click(page, 2)
  // Long enough for a request to leave
  await page.waitForTimeout(500)
  expect(fingerprints(sent)).toEqual(["seen-1"])

  await click(page, 1)
  await expect(page.getByText("Aprovação registrada.")).toBeVisible()
  expect(fingerprints(sent)).toEqual(["seen-1", "seen-2"])
})

test("A double click on an approval with no answer sends one request", async ({
  page,
}) => {
  const now = { answer: toApprove }
  const sent = await serveDecisions(page, now, (route) => route.abort())
  await open(page, toApprove)
  await page.mouse.move(...(await middle(page)))

  await click(page, 1)
  const pressed = Date.now()
  await expect(bar(page)).toContainText("Esta é a situação atual do caso")
  await expect(approve(page)).toBeVisible()
  await page.waitForTimeout(Math.max(0, 200 - (Date.now() - pressed)))
  await click(page, 2)
  await page.waitForTimeout(500)
  expect(sent).toHaveLength(1)
})

test("Coming back to the tab does not swap the values that wait for approval", async ({
  page,
}) => {
  const now = { answer: toApprove }
  const sent = await serveDecisions(page, now, (route, sent) => {
    const [last] = sent.slice(-1)
    if (last.seen_fingerprint === now.answer.seen_fingerprint) {
      now.answer = approvedAs("posted")
      return route.fulfill({ json: now.answer })
    }
    return route.fulfill({
      status: 403,
      json: { code: "data_changed", detail: "Invented" },
    })
  })
  await open(page, toApprove)

  // The case changes while the person is away, and the network comes and goes
  now.answer = changed
  await page.evaluate(() => {
    window.dispatchEvent(new Event("visibilitychange"))
    window.dispatchEvent(new Event("offline"))
    window.dispatchEvent(new Event("online"))
  })
  // Long enough for a load to arrive
  await page.waitForTimeout(500)

  await approve(page).click()
  await expect(bar(page)).toContainText("Os dados mudaram")
  expect(fingerprints(sent)).toEqual(["seen-1"])
  await expect(bar(page)).toContainText(/6\.000,00/)
})

test("A case opened again waits for fresh values, and says that they changed", async ({
  page,
}) => {
  const now = { answer: toApprove }
  await serveDecisions(page, now, (route) => route.abort())
  const items = [row(1, { id: toApprove.id, number: "000819" })]
  await page.route(queueUrl, (route) =>
    route.fulfill({ json: { items, total: 1, page: 1, page_size: 25 } }),
  )
  const link = page.getByRole("link", { name: "Nota fiscal 000819" })
  await page.goto("/")
  await link.click()
  await expect(approve(page)).toBeVisible()
  await page.goBack()

  // The case changed meanwhile, and its new answer is held
  now.answer = changed
  const { wait, release } = held()
  await page.route(`**/api/v1/cases/${toApprove.id}`, async (route) => {
    await wait
    await route.fallback()
  })
  await link.click()
  // The values kept from before are shown, and cannot be approved
  await expect(page.locator("main header")).toContainText(/5\.900,00/)
  await expect(approve(page)).toHaveCount(0)

  release()
  await expect(approve(page)).toBeVisible()
  await expect(bar(page)).toContainText(/6\.000,00/)
  await expect(bar(page).getByRole("alert")).toContainText("Os dados mudaram")
})

test("The bar says the data changed only when it did, whatever brought it", async ({
  page,
}) => {
  const now = { answer: toApprove }
  await serveDecisions(page, now, (route, sent) => {
    // First the ERP does not answer and nothing changes
    if (sent.length === 1) {
      return route.fulfill({
        status: 403,
        json: { code: "erp_unavailable", detail: "Invented" },
      })
    }
    // Then no answer at all, and other values
    now.answer = changed
    return route.abort()
  })
  await open(page, toApprove)
  const said = bar(page).getByText("Os dados mudaram")

  await approve(page).click()
  await expect(bar(page)).toContainText("O ERP não respondeu")
  await expect(approve(page)).toBeVisible()
  await expect(said).toHaveCount(0)

  await approve(page).click()
  await expect(bar(page)).toContainText("ficou sem resposta")
  await expect(said).toBeVisible()

  // Also with no button to offer, on coming back to the tab
  now.answer = { ...toApprove, allowed_actions: [] }
  // A full load forgets what was seen. It is over once the number is shown
  await open(page, toApprove)
  await expect(bar(page)).toHaveCount(0)
  now.answer = { ...changed, allowed_actions: [] }
  await page.evaluate(() => {
    window.dispatchEvent(new Event("visibilitychange"))
  })
  await expect(said).toBeVisible()
})

test("The loads that follow an approval do not take the focus back", async ({
  page,
}) => {
  const now = { answer: toApprove }
  await serveDecisions(page, now, (route) => {
    now.answer = approvedAs("approved")
    return route.fulfill({ json: now.answer })
  })
  await open(page, toApprove)

  await approve(page).press("Enter")
  const note = bar(page).getByRole("status")
  await expect(note).toBeFocused()
  // A click on plain text takes the focus off the note
  await page.getByRole("heading", { level: 1 }).click()
  await expect(note).not.toBeFocused()

  // Two loads of the posting: the first is on the screen when the second comes
  const load = () =>
    page.waitForResponse((response) => response.url().endsWith(toApprove.id))
  await load()
  await load()
  await expect(note).not.toBeFocused()
})

test("On a phone the decision bar hides nothing that has the focus or is selected", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 700 })
  // Three buttons, the longest names: they take two rows
  const now = { answer: toReview }
  await serveDecisions(page, now, (route) => route.abort())
  await open(page, now.answer)
  const pass = button(page, "Encaminhar ao aprovador")
  await expect(pass).toBeVisible()
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    ),
  ).toBeLessThanOrEqual(0)

  // The bar is in view already: the focus on its button moves nothing
  await pass.focus()
  expect(await page.evaluate(() => window.scrollY)).toBe(0)
  await pass.blur()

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
