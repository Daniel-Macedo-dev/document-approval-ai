import { fileURLToPath } from "node:url"
import { expect, type Page, test } from "@playwright/test"

import { type Case, CasesService, UsersService } from "../src/client"
import type { Box } from "./answers/cases"
import { paperDrawn } from "./shots.pages"
import { superuserToken } from "./utils/adminApi"
import { baseURL } from "./utils/baseUrl"
import { expectMarks } from "./utils/marks"
import { randomEmail } from "./utils/random"
import { logInUser, logOutUser } from "./utils/user"

// The first path of the product on the real API, worker, ERP and database: no
// answer is fixed here. It needs the contract of seed_story.py and a database
// that never received these two invoices, as scripts/check.sh gives it.

// Set by `bash scripts/check.sh shots path`, which captures this same run
const shots = process.env.SHOTS
// For one document: a real model may take some minutes
const wait = process.env.MODEL_MODE === "live" ? 5 * 60_000 : 60_000
const password = "invented-password"

test.use({ storageState: { cookies: [], origins: [] } })
// A second try would send the same files again: they would be duplicates
test.describe.configure({ retries: 0 })

const person = async (
  full_name: string,
  role: "sender" | "reviewer" | "approver",
) => {
  const email = randomEmail()
  const approval_level = role === "approver" ? 1 : null
  await UsersService.createUser({
    baseURL,
    auth: await superuserToken(),
    body: { email, password, full_name, role, approval_level },
    throwOnError: true,
  })
  return email
}

const chooseInvoice = async (page: Page) => {
  await page.getByRole("combobox", { name: "Tipo do documento" }).click()
  await page.getByRole("option", { name: "Nota fiscal" }).click()
}

/** Sends the invoice on the screen; gives the case that the server opened. */
const send = async (page: Page, number: string) => {
  await chooseInvoice(page)
  const answer = page.waitForResponse(
    (response) =>
      response.url().endsWith("/api/v1/documents") &&
      response.request().method() === "POST",
  )
  const file = new URL(`./fixtures/paper-${number}.pdf`, import.meta.url)
  await page.locator('input[type="file"]').setInputFiles(fileURLToPath(file))
  const response = await answer
  expect(response.status()).toBe(201)
  return (await response.json()).case_id as string
}

const link = (page: Page, number: string) =>
  page.getByRole("link", { name: `Nota fiscal ${number}` })
const queueRow = (page: Page, number: string) =>
  page.getByRole("row").filter({ has: link(page, number) })
const header = (page: Page) => page.locator("main header")
const approve = (page: Page) =>
  page.getByRole("button", { name: "Aprovar", exact: true })
const seconds = (since: number) => ((Date.now() - since) / 1000).toFixed(1)

const noSideScroll = async (page: Page) => {
  const beyond = await page.evaluate(
    () => document.documentElement.scrollWidth - window.innerWidth,
  )
  expect(beyond, "horizontal scroll").toBeLessThanOrEqual(0)
}

/** The screen as it is, at both widths and themes. Nothing without SHOTS. */
const capture = async (
  page: Page,
  name: string,
  ready: () => Promise<unknown>,
  paper?: Case,
) => {
  if (!shots) return
  const before = page.viewportSize()!
  for (const width of [390, 1440]) {
    for (const theme of ["light", "dark"]) {
      await page.setViewportSize({ width, height: width < 500 ? 844 : 900 })
      await page.evaluate((value) => {
        localStorage.setItem("vite-ui-theme", value)
      }, theme)
      await page.reload()
      await ready()
      // Scrolled, the sticky top bar would be drawn in the middle of the image
      await page.evaluate(() => window.scrollTo(0, 0))
      await page.screenshot({
        path: `../shots/${name}-${width}-${theme}.png`,
        fullPage: true,
        animations: "disabled",
      })
      await noSideScroll(page)
      // On a phone the paper, with its mark, is only there when asked for
      if (paper && width < 500) {
        await page.getByRole("button", { name: "Ver o documento" }).click()
        await paperDrawn(page, paper)
        await page.screenshot({
          path: `../shots/${name}-paper-${width}-${theme}.png`,
          animations: "disabled",
        })
        await noSideScroll(page)
      }
    }
  }
  await page.setViewportSize(before)
  await page.evaluate(() => localStorage.removeItem("vite-ui-theme"))
  await page.reload()
  await ready()
}

test("An invoice goes from its sender to accounts payable", async ({
  page,
}) => {
  test.setTimeout(3 * wait + 3 * 60_000)
  const auth = await superuserToken()
  const read = async (id: string) =>
    (
      await CasesService.readCase({
        baseURL,
        auth,
        path: { id },
        throwOnError: true,
      })
    ).data
  // Asked of the API, more often than the queue asks
  const reaches = (id: string, status: Case["status"]) =>
    expect
      .poll(async () => (await read(id)).status, {
        timeout: wait,
        intervals: [500],
      })
      .toBe(status)
  const ana = await person("Ana Exemplo", "sender")
  const bruno = await person("Bruno Modelo", "reviewer")
  const carla = await person("Carla Exemplo", "approver")

  // 000819 goes first: the checks count only what was received before, and
  // 000812 would otherwise hold 000819 back
  await logInUser(page, ana, password)
  let sent = Date.now()
  const good = await send(page, "000819")
  await reaches(good, "waiting_approval")
  console.log(`000819: ${seconds(sent)} s from upload to waiting_approval`)
  sent = Date.now()
  const blocked = await send(page, "000812")
  await reaches(blocked, "waiting_review")
  console.log(`000812: ${seconds(sent)} s from upload to waiting_review`)

  await expect(queueRow(page, "000819")).toContainText("Aguardando aprovação", {
    timeout: 10_000,
  })
  await link(page, "000819").click()
  await expect(header(page)).toContainText("Aguardando aprovação")
  await expect(approve(page)).toHaveCount(0)
  await logOutUser(page)

  await logInUser(page, bruno, password)
  await expect(queueRow(page, "000812")).toContainText("Aguardando revisão")
  await capture(page, "queue-real", () =>
    expect(link(page, "000812")).toBeVisible(),
  )
  await link(page, "000812").click()
  // It opens on a failure, marked on the paper
  const current = page.locator('[aria-current="true"]')
  await expect(current).toContainText("Não conforme")
  await expect(page.getByTestId("place-mark").first()).toBeVisible({
    timeout: 30_000,
  })
  const totalCheck = page.getByRole("button", { name: /K6/ })
  await totalCheck.click()
  await expect(current).toContainText("K6")
  const held = await read(blocked)
  const total = held.fields.find((field) => field.name === "total")!
  await expectMarks(page, total.boxes as Box[])
  await capture(
    page,
    "document-real-waiting_review",
    async () => {
      await expect(header(page)).toContainText("Aguardando revisão")
      // Each load opens on the first failure: the captures show the total
      await totalCheck.click()
      if (page.viewportSize()!.width >= 1024) await paperDrawn(page, held)
    },
    held,
  )
  await logOutUser(page)

  await logInUser(page, carla, password)
  await link(page, "000819").press("Enter")
  await expect(approve(page)).toBeVisible()
  const waiting = await read(good)
  await capture(page, "document-real-waiting_approval", async () => {
    await expect(approve(page)).toBeVisible()
    if (page.viewportSize()!.width >= 1024) await paperDrawn(page, waiting)
  })

  const pressed = Date.now()
  await approve(page).click()
  await reaches(good, "posted")
  console.log(`000819: ${seconds(pressed)} s from the approval to posted`)
  await expect(header(page)).toContainText("Lançado", { timeout: 10_000 })

  await page.reload()
  await expect(header(page)).toContainText("Lançado")
  // From the ERP: due on a Sunday, so paid on the Monday
  const paid = page.getByText(/R\$\s5\.900,00, com pagamento em 21\/12\/2026/)
  await expect(paid).toBeVisible()
  await expect(approve(page)).toHaveCount(0)
  await expect(page.getByRole("region", { name: "Histórico" })).toContainText(
    "Carla Exemplo",
  )
  const posted = await read(good)
  await capture(page, "document-real-posted", async () => {
    await expect(paid).toBeVisible()
    if (page.viewportSize()!.width >= 1024) await paperDrawn(page, posted)
  })
})

test("A file that is not a PDF is refused with its reason", async ({
  page,
}) => {
  await logInUser(page, await person("Ana Exemplo", "sender"), password)
  await chooseInvoice(page)
  await page.locator('input[type="file"]').setInputFiles({
    name: "nota.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("Invented text"),
  })
  await expect(page.getByRole("alert")).toHaveText(
    "nota.pdf: Este arquivo não é seguro e foi recusado",
  )
})
