import AxeBuilder from "@axe-core/playwright"
import { expect, type Page, test } from "@playwright/test"

import type { Case, Reason } from "../src/client"
import {
  answers,
  columnsConfirmed,
  paper812,
  paper819,
  serve,
  serveColumns,
  sheets,
  toConfirm,
} from "./answers/cases"
import { serveUser } from "./answers/upload"
import { expectMarks } from "./utils/marks"

const open = async (page: Page, answer: Case) => {
  await serve(page, answer)
  await page.goto(`/cases/${answer.id}`)
  await expect(page.getByRole("heading", { level: 1 })).toContainText(
    answer.document.number!,
  )
}

// What is selected, as a screen reader hears it
const selected = (page: Page) => page.locator('[aria-current="true"]')

test("The blocked invoice opens with the mark on the total, and another value moves it", async ({
  page,
}) => {
  await open(page, answers.blocked)
  await expectMarks(page, [paper812.total])

  await page.getByRole("cell", { name: "17/11/2026" }).click()
  await expectMarks(page, [paper812.issue_date])
})

test("Another case, opened inside the application, shows its own paper and mark", async ({
  page,
}) => {
  await serve(page, answers.blocked)
  await open(page, answers.duplicate)
  await expectMarks(page, [paper819.number])

  const file = page.waitForRequest((request) =>
    request.url().endsWith(`${answers.blocked.document.id}/file`),
  )
  await page.locator(`a[href="/cases/${answers.blocked.id}"]`).click()
  await file
  await expectMarks(page, [paper812.total])
})

test("A check marks every value of what failed, not of what could not be checked", async ({
  page,
}) => {
  await open(page, answers.sums)

  await expectMarks(page, [
    paper819["lines.1.quantity"],
    paper819["lines.1.unit_price"],
    paper819["lines.1.line_total"],
  ])
})

test("On a phone the paper opens from a value, and the focus comes back to it", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await open(page, answers.blocked)
  await expect(page.locator("embedpdf-viewer")).toHaveCount(0)

  const value = page
    .getByRole("row")
    .filter({ hasText: "17/11/2026" })
    .getByRole("button")
  await value.press("Enter")
  await expectMarks(page, [paper812.issue_date])

  await page.keyboard.press("Escape")
  await expect(page.getByRole("dialog")).toHaveCount(0)
  await expect(value).toBeFocused()
})

// The paper says it cannot be shown, and the evidence still answers
const expectUnshown = async (page: Page) => {
  await expect(page.getByRole("alert")).toContainText(
    "Não foi possível mostrar o documento.",
  )
  const field = page.getByRole("row").filter({ hasText: "17/11/2026" })
  await field.getByRole("cell", { name: "17/11/2026" }).click()
  await expect(field.locator('[aria-current="true"]')).toHaveCount(1)
}

test("A viewer that does not download leaves the evidence, and a reload brings the paper", async ({
  page,
}) => {
  const script = /\/DocumentViewer[-.]/
  await page.route(script, (route) => route.abort())
  await open(page, answers.blocked)
  await expectUnshown(page)

  await page.unroute(script)
  await page.getByRole("button", { name: "Recarregar a página" }).click()
  await expectMarks(page, [paper812.total])
})

test("A file that is not a PDF says so, and the evidence stays usable", async ({
  page,
}) => {
  await serve(page, answers.blocked)
  // Added after the answer's own file, so this one is served
  await page.route("**/api/v1/documents/*/file", (route) =>
    route.fulfill({ contentType: "application/pdf", body: "Invented text" }),
  )
  await page.goto(`/cases/${answers.blocked.id}`)
  await expectUnshown(page)
})

test("A file that is not a PDF, then a good one: one click brings the paper", async ({
  page,
}) => {
  await serve(page, answers.blocked)
  const file = "**/api/v1/documents/*/file"
  await page.route(file, (route) =>
    route.fulfill({ contentType: "application/pdf", body: "Invented text" }),
  )
  await page.goto(`/cases/${answers.blocked.id}`)
  // Our words, not those of the viewer's own error, which has the same button
  await expect(page.getByRole("alert")).toContainText(
    "Não foi possível mostrar o documento.",
  )
  const retry = page.getByRole("button", { name: "Tentar novamente" })

  // The answer's own file is served again, held until the page says it waits
  await page.unroute(file)
  let release = () => {}
  const held = new Promise<void>((resolve) => {
    release = resolve
  })
  await page.route(file, async (route) => {
    await held
    await route.fallback()
  })
  await retry.click()
  await expect(
    page.getByRole("status").filter({ hasText: "Carregando o documento" }),
  ).toBeVisible()
  await expect(retry).toHaveCount(0)
  await expect(page.locator("embedpdf-viewer")).toHaveCount(0)

  release()
  await expectMarks(page, [paper812.total])
})

test("On a phone the keyboard reaches the zoom, and Escape closes its menu before the paper", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await open(page, answers.blocked)
  const view = page.getByRole("button", { name: "Ver o documento" })
  await view.press("Enter")
  await expectMarks(page, [paper812.total])
  const close = page.getByRole("button", { name: "Fechar" })
  await expect(close).toBeFocused()

  // Tab goes into the viewer, on to the button after it and around, never to
  // the page behind. The viewer's toolbar has one stop: the zoom field
  const viewer = page.locator("embedpdf-viewer")
  const level = viewer.getByRole("textbox", { name: "Nível de zoom" })
  const back = page.getByRole("button", { name: "Voltar às evidências" })
  for (const [key, target] of [
    ["Tab", level],
    ["Tab", back],
    ["Tab", close],
    ["Shift+Tab", back],
    ["Shift+Tab", level],
  ] as const) {
    await page.keyboard.press(key)
    await expect(target).toBeFocused()
  }

  // The zoom's menu, inside the viewer
  const zoom = viewer.getByRole("button", { name: "Zoom", exact: true })
  await zoom.press("Enter")
  await expect(zoom).toHaveAttribute("aria-expanded", "true")
  await expect(viewer.getByRole("menu")).toBeVisible()

  await page.keyboard.press("Escape")
  await expect(zoom).toHaveAttribute("aria-expanded", "false")
  await expect(page.getByRole("dialog")).toBeVisible()
  await expect(zoom).toBeFocused()

  await page.keyboard.press("Escape")
  await expect(page.getByRole("dialog")).toHaveCount(0)
  await expect(view).toBeFocused()
})

test("A click on a check moves the mark", async ({ page }) => {
  await open(page, answers.blocked)
  await expectMarks(page, [paper812.total])

  await page.getByRole("button", { name: "1 conferência aprovada" }).click()
  await page.getByRole("button", { name: /K2/ }).click()
  await expectMarks(page, [paper812.order_number])
})

test("A price with 6 decimals is shown with all of them", async ({ page }) => {
  await open(page, {
    ...answers.price,
    fields: answers.price.fields.map((field) =>
      field.name === "lines.1.unit_price"
        ? { ...field, value: "33.123456", original_text: "33,123456" }
        : field,
    ),
  })

  await expect(page.getByRole("cell", { name: /33,123456$/ })).toBeVisible()
})

test("The blocked invoice opens on the failed total, and another value can be selected", async ({
  page,
}) => {
  await open(page, answers.blocked)

  await expect(selected(page)).toHaveCount(1)
  await expect(selected(page)).toContainText("K6")
  const check = page.getByRole("region", { name: /K6/ })
  for (const text of ["5.900,00", "6.018,00", "6.195,00", "295,00", "5,00%"]) {
    await expect(check.getByText(text)).toBeVisible()
  }

  await page.getByRole("cell", { name: "17/11/2026" }).click()

  await expect(selected(page)).toHaveCount(1)
  await expect(
    page
      .getByRole("row")
      .filter({ hasText: "17/11/2026" })
      .locator('[aria-current="true"]'),
  ).toHaveCount(1)

  // The same with the keyboard
  await page.getByRole("button", { name: /K6/ }).press("Enter")
  await expect(selected(page)).toContainText("K6")
  await expect(check).toBeVisible()
})

test("An unclear date is shown as printed, and a missing one in words", async ({
  page,
}) => {
  await open(page, answers.unclear)

  // As the page printed it: a browser would read it as 11 October
  await expect(page.getByRole("cell", { name: "10/11/2026" })).toBeVisible()
  await expect(
    page.getByRole("row").filter({ hasText: "Não informado" }),
  ).toHaveCount(1)
})

test("A unit price keeps its decimals, and a day that does not exist stays text", async ({
  page,
}) => {
  await open(page, answers.price)

  await expect(page.getByRole("cell", { name: /33,335$/ })).toBeVisible()
  await expect(page.getByRole("cell", { name: /6\.195,00/ })).toHaveCount(2)
  await expect(page.getByRole("cell", { name: "2026-02-30" })).toBeVisible()
  const check = page.getByRole("region", { name: /K5/ })
  for (const text of [/33,334$/, /33,3349$/, /0,0009$/]) {
    await expect(check.getByText(text)).toBeVisible()
  }
  await expect(page.getByText(/diferença de R\$\s0,0009/)).toBeVisible()
})

test("A part that could not be checked does not hide what failed", async ({
  page,
}) => {
  await open(page, answers.mixed)

  await expect(page.getByText("3 unidades acima do permitido.")).toBeVisible()
  // The first citation on the page is the one under the sentence
  await expect(page.getByText(/^Regra K4/).first()).toContainText(
    "Política POL-04, seção 2.1",
  )
  const check = page.getByRole("region", { name: /K4/ })
  await expect(check.getByText("—", { exact: true })).toHaveCount(1)
  await expect(check.getByText("Código do item (item 2)")).toBeVisible()
  // One column for the difference, also where nothing was expected
  const [first, second] = await check
    .getByRole("heading", { name: "Diferença" })
    .all()
  expect((await first.boundingBox())?.x).toBe((await second.boundingBox())?.x)
})

test("A decided case no longer says that it waits for a person", async ({
  page,
}) => {
  await open(page, { ...answers.modelError, status: "sent_back" })

  await expect(page.getByText("Devolvido ao remetente.")).toBeVisible()
  await expect(page.getByText(/aguarda uma pessoa/)).toHaveCount(0)
})

test("A note names who wrote the explanation, only while the case waits", async ({
  page,
}) => {
  await open(page, answers.byCode)
  await expect(
    page.getByRole("note", { name: /^Escrito por código\./ }),
  ).toBeVisible()

  await open(page, { ...answers.byModel, status: "waiting_approval" })
  await expect(
    page.getByRole("note", { name: /^Escrito pelo modelo\./ }),
  ).toBeVisible()

  // With no explanation, and once a person has decided
  const silent: Case[] = [
    answers.blocked,
    { ...answers.byCode, status: "sent_back" },
  ]
  for (const answer of silent) {
    await open(page, answer)
    await expect(page.getByRole("note")).toHaveCount(0)
  }
})

test("Only an invoice has a total in its title", async ({ page }) => {
  const { document } = answers.waiting
  await open(page, {
    ...answers.waiting,
    total: null,
    document: { ...document, type: "contract" },
  })

  const title = page
    .locator("header")
    .filter({ has: page.getByRole("heading", { level: 1 }) })
  await expect(title).toContainText("Contrato")
  await expect(title).not.toContainText("Total")
})

// Everything the checks send (backend/app/checks): a new one needs its words
const sentKeys = `supplier recipient_cnpj supplier_cnpj supplier_name status
  order order_number order_number_2 line line_total total freight other_charges
  taxes discount lines.1.unit_price lines.1.line_total amount item items up_to
  ordered delivered already_counted quantity sum units order_total maximum
  charged percent earlier_documents case_id number received_at payable_id
  payment_date pages pages_read max_items due_date valid_from valid_until
  payment_term_days unit_price contract days clause page`.split(/\s+/)
const sentStatuses = {
  supplier: ["active", "inactive"],
  status: `open closed cancelled received reading checking waiting_review
    waiting_approval approved rejected sent_back posting posted`.split(/\s+/),
  order: ["open"],
  valid_until: ["None"],
}
// Separated by commas, as some of these names hold spaces
const sentMissing =
  `check,buyer_cnpj,supplier_cnpj,supplier_name,recipient_cnpj,
  supplier list,supplier,order,order_number,lines,lines.1.item,lines.1.quantity,
  lines.1.unit_price,lines.1.line_total,freight,other_charges,taxes,discount,
  total,counted cases,model,reading,erp,number,amendment_number,delivery of P-204,
  contract price,one contract price,
  LINE_ROUNDING_TOLERANCE,QUANTITY_TOLERANCE,TOTAL_TOLERANCE_PERCENT,
  UNIT_PRICE_TOLERANCE,DUE_DATE_EARLY_TOLERANCE,pages,MAX_ITEMS_PER_DOCUMENT,
  complete reading,issue_date,due_date,due_date.2,one due date,
  contract due date,accepted contract,payment_term_days,one payment term,
  a change,approved contract,valid_from,valid_until`.split(/,\s*/)

test("Everything the checks send has words and its own format", async ({
  page,
}) => {
  const special: Record<string, string> = {
    received_at: "2026-11-21T13:00:00.123456+00:00",
    payment_date: "2026-12-20",
    due_date: "2026-12-17",
    valid_from: "2026-01-01",
    valid_until: "2026-12-31",
    sum: "51.125",
  }
  const found = [
    Object.fromEntries(sentKeys.map((key) => [key, special[key] ?? "7"])),
    ...Object.entries(sentStatuses).flatMap(([key, values]) =>
      values.map((value) => ({ [key]: value })),
    ),
    ...sentMissing.map((missing) => ({ missing })),
  ]
  const [{ findings }] = answers.blocked.checks
  await open(page, {
    ...answers.blocked,
    checks: [
      {
        rule: "K7",
        result: "fail",
        findings: found.map((values) => ({
          ...findings[0],
          expected: {},
          found: values,
        })),
      },
    ],
  })

  const check = page.getByRole("region", { name: /K7/ })
  await expect(check.getByText("51,125")).toBeVisible()
  await expect(check.getByText("20/12/2026")).toBeVisible()
  for (const date of ["17/12/2026", "01/01/2026", "31/12/2026"]) {
    await expect(check.getByText(date)).toBeVisible()
  }
  await expect(check.getByText(/21\/11\/2026\D+\d{2}:00/)).toBeVisible()
  await expect(check.getByText("Preço unitário (item 1)").first()).toBeVisible()
  await expect(
    check.getByText(/Outro dado|Dado não identificado|⟦/),
  ).toHaveCount(0)
  const raw = [
    ...sentKeys,
    ...Object.values(sentStatuses).flat(),
    ...sentMissing,
  ]
  for (const text of raw) {
    await expect(check.getByText(text, { exact: true }), text).toHaveCount(0)
  }
})

// Every Reason of backend/app/statuses.py: a new one needs its words
const sentReasons = `not_registered inactive_supplier buyers_own_cnpj
  other_recipient order_not_found order_closed order_cancelled other_supplier
  more_than_one_order line_total_differs total_differs negative_value
  total_not_above_zero quantity_above_allowed item_not_on_order
  quantity_not_above_zero price_above_contract contract_not_valid_on_date
  total_above_tolerance same_file same_number due_too_early end_before_start
  price_not_above_zero negative_term data_missing data_unclear erp_unavailable
  model_error order_not_valid no_supplier no_delivery_record no_contract_price
  contracts_disagree more_than_one_due_date pages_not_read too_many_items
  no_approved_contract`.split(/\s+/) as Reason[]

test("Every reason a check sends has its own words", async ({ page }) => {
  const [{ findings }] = answers.blocked.checks
  await open(page, {
    ...answers.blocked,
    checks: [
      {
        rule: "K7",
        result: "fail",
        findings: sentReasons.map((reason) => ({
          ...findings[0],
          reason,
          expected: {},
          found: {},
        })),
      },
    ],
  })

  // With nothing expected or found, the reason is each finding's only paragraph
  const check = page.getByRole("region", { name: /K7/ })
  const shown = check.getByRole("paragraph")
  await expect(shown).toHaveCount(sentReasons.length)
  await expect(
    check.getByText(/A conferência K7|Não foi possível fazer a conferência/),
  ).toHaveCount(0)
  expect(new Set(await shown.allTextContents()).size).toBe(sentReasons.length)
})

test("A server error offers to try again, and then the page opens", async ({
  page,
}) => {
  const answer = answers.waiting
  let failing = true
  await page.route(`**/api/v1/cases/${answer.id}`, (route) =>
    failing
      ? route.fulfill({ status: 500, json: { detail: "Invented failure" } })
      : route.fulfill({ json: answer }),
  )
  await page.goto(`/cases/${answer.id}`)

  // The page asks three times, with a pause, before it gives up
  const retry = page.getByRole("button", { name: "Tentar novamente" })
  await expect(retry).toBeVisible({ timeout: 15000 })
  failing = false
  await retry.click()

  await expect(page.getByRole("heading", { level: 1 })).toContainText(
    answer.document.number!,
  )
})

test("A delivery sheet marks the cells of a check, and gives its file only when told to", async ({
  page,
}) => {
  const answer = sheets.long
  let asked = 0
  let release = () => {}
  const held = new Promise<void>((resolve) => {
    release = resolve
  })
  await serve(page, answer)
  await page.route("**/api/v1/documents/*/file", async (route) => {
    asked += 1
    await held
    await route.fulfill({ body: "Invented sheet" })
  })
  await page.goto(`/cases/${answer.id}`)

  // Item and quantity of line 35, marked on opening with no scroll to them
  const lines = page.getByRole("table", { name: "Linhas da planilha" })
  const marked = lines.locator('[aria-current="true"]')
  await expect(marked).toHaveCount(2)
  await expect(marked.first()).not.toBeInViewport()
  await expect(page.locator('dl [aria-current="true"]')).toHaveCount(1)
  await expect(page.locator("embedpdf-viewer")).toHaveCount(0)

  await lines.getByRole("button", { name: /P-001/ }).press("Enter")
  await expect(marked).toHaveCount(1)
  const check = page.getByRole("button", { name: /K4/ })
  await check.press("Enter")
  await expect(marked).toHaveCount(2)
  await expect(marked.first()).toBeInViewport()
  await expect(check).toBeInViewport()

  const { violations } = await new AxeBuilder({ page })
    .exclude('[data-testid="user-menu"]')
    .analyze()
  expect(
    violations
      .filter((v) => v.impact === "serious" || v.impact === "critical")
      .map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(", ")}`),
  ).toEqual([])

  expect(asked).toBe(0)
  const saved = page.waitForEvent("download")
  await page.getByRole("button", { name: "Baixar o arquivo" }).click()
  await page.getByRole("button", { name: "Baixando…" }).press("Enter")
  release()
  expect((await saved).suggestedFilename()).toBe(answer.document.file_name)
  expect(asked).toBe(1)

  const before = await lines.textContent()
  await page.reload()
  await expect(lines).toHaveText(before!)
})

const columnsOf = (page: Page) =>
  page.getByRole("region", { name: "Colunas desta planilha" })

test("A reviewer confirms the columns with one request, however often pressed", async ({
  page,
}) => {
  const now = { answer: toConfirm }
  let release = () => {}
  const held = new Promise<void>((resolve) => {
    release = resolve
  })
  const sent = await serveColumns(page, now, async (route) => {
    await held
    now.answer = columnsConfirmed
    await route.fulfill({ json: now.answer })
  })
  await serveUser(page, "reviewer")
  // Not "open", whose fixed answer would hide the one that changes
  await page.goto(`/cases/${toConfirm.id}`)

  const columns = columnsOf(page)
  const confirm = columns.getByRole("button", { name: "Confirmar colunas" })
  await expect(confirm).toBeVisible()
  const { violations } = await new AxeBuilder({ page })
    .include('section[aria-label="Colunas desta planilha"]')
    .analyze()
  expect(
    violations
      .filter((v) => v.impact === "serious" || v.impact === "critical")
      .map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(", ")}`),
  ).toEqual([])

  await confirm.focus()
  await page.keyboard.press("Enter")
  await page.keyboard.press("Enter")
  await expect(
    columns.getByRole("button", { name: "Confirmando…" }),
  ).toBeDisabled()
  release()

  await expect(columns.getByText(/^Colunas confirmadas/)).toHaveText(
    "Colunas confirmadas: código A, descrição B, quantidade C.",
  )
  await expect(columns.getByText(/^Colunas confirmadas/)).toBeFocused()
  await expect(columns.getByRole("button")).toHaveCount(0)
  expect(sent).toEqual([
    {
      columns: {
        item: "A",
        description: "B",
        quantity: "C",
        header_rows: [9],
      },
      seen_fingerprint: "seen-1",
    },
  ])
})

test("The second of two reviewers sees the confirmed columns and the refusal", async ({
  page,
}) => {
  const now = { answer: toConfirm }
  const sent = await serveColumns(page, now, (route) => {
    now.answer = columnsConfirmed
    return route.fulfill({
      status: 403,
      json: { code: "data_changed", detail: "Invented" },
    })
  })
  await serveUser(page, "reviewer")
  await page.goto(`/cases/${toConfirm.id}`)

  const columns = columnsOf(page)
  await columns.getByRole("button", { name: "Confirmar colunas" }).dblclick()

  await expect(columns.getByText(/^Colunas confirmadas/)).toBeVisible()
  // The refusal, and nothing that claims it worked
  await expect(columns.getByRole("alert")).toHaveText(
    "Os dados mudaram. Confira os novos valores",
  )
  await expect(columns.getByRole("alert")).toBeFocused()
  await expect(columns.getByRole("button")).toHaveCount(0)
  expect(sent).toHaveLength(1)
})

test("A sender, or a sheet with no quantity column, gets no button to confirm", async ({
  page,
}) => {
  await serveUser(page, "sender")
  await open(page, sheets.waiting)
  // The role has arrived: a button for it would be there
  await expect(page.getByTestId("user-menu")).toContainText("Ana Exemplo")

  const columns = columnsOf(page)
  await expect(columns.locator("dd")).toHaveText(["A", "B", "C"])
  await expect(columns.getByRole("button")).toHaveCount(0)

  // Its reviewer, when no quantity column was found
  await serveUser(page, "reviewer")
  await open(page, {
    ...toConfirm,
    sheet_columns: { ...toConfirm.sheet_columns!, quantity: null },
  })
  await expect(page.getByTestId("user-menu")).toContainText("Ana Exemplo")
  await expect(columns).toContainText(
    "A coluna da quantidade não foi encontrada.",
  )
  await expect(columns.getByRole("button")).toHaveCount(0)
})

test("The blocked invoice has no serious accessibility violation", async ({
  page,
}) => {
  await open(page, answers.blocked)
  await expect(selected(page)).toBeVisible()
  await expectMarks(page, [paper812.total])

  // Left out, and only it: the account button of the top bar, shared by every
  // screen, has a label without the name it shows (Common/UserMenu.tsx)
  const { violations } = await new AxeBuilder({ page })
    .exclude('[data-testid="user-menu"]')
    .analyze()

  expect(
    violations
      .filter((v) => v.impact === "serious" || v.impact === "critical")
      .map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(", ")}`),
  ).toEqual([])
})
