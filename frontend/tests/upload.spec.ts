import { expect, type Page, test } from "@playwright/test"

import { queueUrl, row } from "./answers/queue"
import { accepted, serveUser, unsafe, uploadUrl } from "./answers/upload"

const give = async (page: Page, name: string) => {
  await page.getByRole("combobox", { name: "Tipo do documento" }).click()
  await page.getByRole("option", { name: "Nota fiscal" }).click()
  // Dropped, as a person does, on the line that asks for the file
  const file = await page.evaluateHandle((name) => {
    const data = new DataTransfer()
    data.items.add(
      new File(["%PDF-1.4 invented"], name, { type: "application/pdf" }),
    )
    return data
  }, name)
  await page
    .getByText("Escolha o tipo e solte aqui")
    .dispatchEvent("drop", { dataTransfer: file })
}

test("A sender drops a file, and its row appears and moves", async ({
  page,
}) => {
  await serveUser(page, "sender")
  let sent = false
  let asked = 0
  await page.route(queueUrl, (route) => {
    const status = asked > 0 ? "waiting_approval" : "received"
    if (sent) asked++
    const items = sent ? [row(2, { status }), row(1)] : [row(1)]
    return route.fulfill({
      json: { items, total: items.length, page: 1, page_size: 25 },
    })
  })
  await page.route(uploadUrl, (route) => {
    sent = true
    return route.fulfill({ status: 201, json: accepted })
  })
  await page.goto("/")
  const found = page.getByRole("row").filter({ hasText: "000802" })
  await give(page, "nota-802.pdf")

  await expect(found).toContainText("Recebido")
  await expect(found).toContainText("Aguardando aprovação", { timeout: 10000 })
})

// The ways out of the queue that do not load the page again
const ways = [
  {
    to: "a document",
    leave: (page: Page) =>
      page.getByRole("link", { name: "Nota fiscal 000801" }).click(),
    address: new RegExp(`/cases/${row(1).id}$`),
  },
  {
    to: "the settings",
    leave: async (page: Page) => {
      await page.getByTestId("user-menu").click()
      await page.getByRole("menuitem", { name: "Configurações" }).click()
    },
    address: /\/settings$/,
  },
]

for (const { to, leave, address } of ways) {
  test(`An upload that ends after the sender left for ${to} leaves them there`, async ({
    page,
  }) => {
    await serveUser(page, "sender")
    await page.route(queueUrl, (route) =>
      route.fulfill({
        json: { items: [row(1)], total: 1, page: 1, page_size: 25 },
      }),
    )
    await page.route("**/api/v1/cases/*-*", (route) =>
      route.fulfill({ status: 403, json: { code: "not_found", detail: "" } }),
    )
    let release = () => {}
    const held = new Promise<void>((resolve) => {
      release = resolve
    })
    await page.route(uploadUrl, async (route) => {
      await held
      await route.fulfill({ status: 201, json: accepted })
    })
    await page.goto("/")
    const sent = page.waitForRequest(uploadUrl)
    await give(page, "nota-802.pdf")
    const request = await sent
    await leave(page)
    await expect(page).toHaveURL(address)

    release()
    await (await request.response())!.finished()
    // Long enough for the page to act on the answer
    await page.waitForTimeout(500)
    await expect(page).toHaveURL(address)
  })
}

test("A refused file says why, and adds no row", async ({ page }) => {
  await serveUser(page, "sender")
  await page.route(queueUrl, (route) =>
    route.fulfill({
      json: { items: [row(1)], total: 1, page: 1, page_size: 25 },
    }),
  )
  await page.route(uploadUrl, (route) =>
    route.fulfill({ status: 403, json: unsafe }),
  )
  await page.goto("/")
  await give(page, "planilha.pdf")

  await expect(page.getByRole("alert")).toHaveText(
    "planilha.pdf: Este arquivo não é seguro e foi recusado",
  )
  // The head and the one document that was there
  await expect(page.getByRole("row")).toHaveCount(2)
})
