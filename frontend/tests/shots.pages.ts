import { expect, type Page, type Route } from "@playwright/test"

import { type Case, type CaseList, UsersService } from "../src/client"
import {
  answers,
  approvedAs,
  changed,
  columnsConfirmed,
  columnsNoSupplier,
  decidedAs,
  missingId,
  serve,
  serveColumns,
  serveDecisions,
  serveMissing,
  sheets,
  toApprove,
  toConfirm,
  toDecide,
  toReview,
} from "./answers/cases"
import { serveHistory } from "./answers/history"
import { edges, empty, full, queueUrl, serveQueue } from "./answers/queue"
import { pdf, serveUser, unsafe, uploadUrl } from "./answers/upload"
import { superuserToken } from "./utils/adminApi"

const see = (page: Page, text: string) =>
  expect(page.getByText(text, { exact: true }).first()).toBeVisible()

const open = async (page: Page, path: string, text: string) => {
  await page.goto(path)
  await see(page, text)
}

const press = (page: Page, name: string) =>
  page.getByRole("button", { name }).click()

const login = (page: Page) => open(page, "/login", "Entrar na sua conta")
const profile = (page: Page) => open(page, "/settings", "Seus dados")
const parts = (page: Page) => open(page, "/parts", "Componentes")

const loginErrors = async (page: Page) => {
  await login(page)
  await press(page, "Entrar")
  await see(page, "A senha é obrigatória")
}

// Invented people. The server refuses an address that already exists, so the
// refusal is ignored; the address expected on the page proves they are there
const users = async (page: Page) => {
  const baseURL = process.env.PLAYWRIGHT_BASE_URL
  const auth = await superuserToken()
  const password = "invented-password"
  for (const [email, full_name, role, approval_level] of [
    ["ana@example.com", "Ana Exemplo", "sender", null],
    [
      "bruno.modelo@example.com",
      "Bruno Modelo de Nome Bastante Comprido",
      "reviewer",
      null,
    ],
    ["carla@example.com", "", "approver", 1],
  ] as const) {
    const is_active = full_name !== ""
    const body = {
      email,
      full_name,
      password,
      is_active,
      role,
      approval_level,
    }
    await UsersService.createUser({ baseURL, auth, body }).catch(() => {})
  }
  await open(page, "/admin", "carla@example.com")
}

// The keyboard reaches the name, then the Administration section
const usersFocus = async (page: Page) => {
  await users(page)
  await page.keyboard.press("Tab")
  await page.keyboard.press("Tab")
}

const userAdd = async (page: Page) => {
  await users(page)
  await press(page, "Novo usuário")
  await see(page, "Definir senha *")
}

// The form of an approver, which alone has the level
const userAddApprover = async (page: Page) => {
  await userAdd(page)
  // Leaving the empty e-mail field would show its error
  await page.getByPlaceholder("E-mail").fill("dora@example.com")
  await page.getByLabel("Papel").click()
  await page.getByRole("option", { name: "Aprovador" }).click()
  await page.getByLabel("Alçada").click()
  await page.getByRole("option", { name: "Nível 2" }).click()
  await see(page, "Nível 2")
}

const userEditApprover = async (page: Page) => {
  await users(page)
  await press(page, "Ações para carla@example.com")
  await page.getByRole("menuitem", { name: "Editar usuário" }).click()
  await see(page, "Nível 1")
}

const userDelete = async (page: Page) => {
  await users(page)
  await press(page, "Ações para ana@example.com")
  await page.getByRole("menuitem", { name: "Excluir usuário" }).click()
  await see(page, "Excluir")
}

const password = async (page: Page) => {
  await profile(page)
  await page.getByRole("tab", { name: "Senha" }).click()
  await see(page, "Alterar senha")
}

// The same without colour: the three results must still differ
const partsGrey = async (page: Page) => {
  await parts(page)
  await page.addStyleTag({ content: "html { filter: grayscale(1) }" })
}

const narrow = (page: Page) => page.viewportSize()!.width < 1024

// The paper is drawn, and the mark too where something on it did not pass
export const paperDrawn = async (page: Page, answer: Case) => {
  await expect(
    page
      .locator('embedpdf-viewer [style*="isolation: isolate"]')
      .locator("img, canvas")
      .first(),
  ).toBeAttached({ timeout: 30_000 })
  const failed = answer.checks.some((check) => check.result !== "pass")
  if (failed && answer.fields.length) {
    await expect(page.getByTestId("place-mark").first()).toBeVisible()
  }
  // The page image at its final size arrives after the layout
  await page.waitForTimeout(1000)
}

// A case answered by a fixed answer, not by the server
const caseOpened = async (page: Page, answer: Case) => {
  await page.goto(`/cases/${answer.id}`)
  await expect(page.getByRole("heading", { level: 1 })).toContainText(
    answer.document.number!,
  )
}

const casePage = (answer: Case) => async (page: Page) => {
  await serve(page, answer)
  await caseOpened(page, answer)
  // A case still being read shows no paper, a sheet none at all, and a phone
  // only on demand
  const noPaper =
    answer.status === "reading" || answer.document.type === "delivery_sheet"
  if (!narrow(page) && !noPaper) {
    await paperDrawn(page, answer)
  }
}

const inEnglish = (answer: Case) => async (page: Page) => {
  await page.addInitScript(() => localStorage.setItem("language", "en"))
  await casePage(answer)(page)
}

// The history is below the fold: what stands in view once it is scrolled to
const historyShown =
  (text: string, { failing = false, scroll = true } = {}) =>
  async (page: Page) => {
    await serve(page, toDecide)
    if (failing) {
      await page.route("**/api/v1/cases/*/history", (route) =>
        route.fulfill({ status: 500 }),
      )
    } else {
      await serveHistory(page, toDecide.id)
    }
    await caseOpened(page, toDecide)
    if (!narrow(page)) await paperDrawn(page, toDecide)
    await see(page, text)
    // To its end, which the scroll padding keeps above the decision bar
    if (scroll) {
      await page
        .getByRole("region", { name: "Histórico" })
        .evaluate((section) => section.scrollIntoView({ block: "end" }))
    }
  }

// The paper opened from the total in the table of fields
const paperFromValue = async (page: Page) => {
  await serve(page, answers.blocked)
  await caseOpened(page, answers.blocked)
  await page
    .getByRole("cell", { name: /6\.195,00/ })
    .first()
    .click()
  await paperDrawn(page, answers.blocked)
}

const paperFailed = async (page: Page) => {
  await serve(page, answers.blocked)
  await page.route("**/api/v1/documents/*/file", (route) =>
    route.fulfill({ status: 404, json: { detail: "Invented failure" } }),
  )
  await caseOpened(page, answers.blocked)
  if (narrow(page)) await press(page, "Ver o documento")
  await see(page, "Não foi possível mostrar o documento.")
}

const documentMissing = async (page: Page) => {
  await serveMissing(page)
  await open(page, `/cases/${missingId}`, "Este caso não existe")
}

const queue = (answer: CaseList, text: string) => async (page: Page) => {
  await serveQueue(page, answer)
  await open(page, "/", text)
}

const queueError = async (page: Page) => {
  await page.route(queueUrl, (route) => route.fulfill({ status: 500 }))
  await open(page, "/", "Não foi possível carregar a fila")
}

const queueGrey = async (page: Page) => {
  await queue(full, "Nota fiscal 000810")(page)
  await page.addStyleTag({ content: "html { filter: grayscale(1) }" })
}

// The decision bar after a press on "Aprovar": what the server does, and the
// words that show it has arrived
const decided =
  (
    decide: (route: Route, now: { answer: Case }) => unknown,
    text: string,
    grey = false,
  ) =>
  async (page: Page) => {
    const now = { answer: toApprove }
    await serveDecisions(page, now, (route) => decide(route, now))
    await caseOpened(page, now.answer)
    if (!narrow(page)) await paperDrawn(page, now.answer)
    await press(page, "Aprovar")
    await see(page, text)
    if (grey) await greyed(page)
  }

// The dialog of an action that asks for a reason. With "after", what the case is
// once the server answers: with the decision, or with a refusal
const asking =
  (answer: Case, action: string, after?: Case, refusal?: string) =>
  async (page: Page) => {
    const now = { answer }
    await serveDecisions(page, now, (route) => {
      if (!after) return
      now.answer = after
      return refusal ? refuse(route, refusal) : route.fulfill({ json: after })
    })
    await caseOpened(page, answer)
    if (!narrow(page)) await paperDrawn(page, answer)
    await press(page, action)
    await see(page, "Motivo")
  }

// The button of the dialog, named as the one that opened it
const confirm = (page: Page, action: string) =>
  page.getByRole("dialog").getByRole("button", { name: action }).click()

const reasonMissing = async (page: Page) => {
  await asking(toDecide, "Rejeitar")(page)
  await confirm(page, "Rejeitar")
  await see(page, "O motivo é obrigatório")
}

// The bar after a reason was sent, and the words that show the answer arrived
const reasonSent =
  (answer: Case, action: string, after: Case, text: string, refusal?: string) =>
  async (page: Page) => {
    await asking(answer, action, after, refusal)(page)
    await page.getByLabel("Motivo").fill("Total acima do pedido de compra.")
    await confirm(page, action)
    await see(page, text)
  }

const greyed = (page: Page) =>
  page.addStyleTag({ content: "html { filter: grayscale(1) }" })

const refuse = (route: Route, code: string) =>
  route.fulfill({ status: 403, json: { code, detail: "Invented" } })

const aboveLimit = (route: Route) => refuse(route, "above_limit")

const dataChanged = (route: Route, now: { answer: Case }) => {
  now.answer = changed
  return refuse(route, "data_changed")
}

const posted = (route: Route, now: { answer: Case }) => {
  now.answer = approvedAs("posted")
  return route.fulfill({ json: now.answer })
}

const readyGrey = async (page: Page) => {
  await casePage(toApprove)(page)
  await greyed(page)
}

// The mark on the dark head of the invoice, chosen by the value in the table
const markOn =
  (value: string, grey = false) =>
  async (page: Page) => {
    await serve(page, answers.blocked)
    await caseOpened(page, answers.blocked)
    await page
      .getByRole("row")
      .filter({ hasText: value })
      .getByRole("button")
      .click()
    await paperDrawn(page, answers.blocked)
    if (grey) await greyed(page)
  }

const cnpj = "00.000.014/0001-00"

// The end of the scroll, where the bar stands after the evidence
const readyAtEnd = async (page: Page) => {
  await casePage(toApprove)(page)
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight))
}

const hint = "Escolha o tipo e solte aqui"

const queueAs =
  (role: "sender" | "approver", answer: CaseList, text: string) =>
  async (page: Page) => {
    await serveUser(page, role)
    await queue(answer, text)(page)
  }

const sender = async (page: Page) => {
  await queueAs("sender", full, "Nota fiscal 000810")(page)
  await see(page, hint)
}

// The sender chooses a type and gives a file with a long name
const give = async (page: Page) => {
  await sender(page)
  await page.getByRole("combobox", { name: "Tipo do documento" }).click()
  await page.getByRole("option", { name: "Nota fiscal" }).click()
  await page
    .locator('input[type="file"]')
    .setInputFiles(pdf("nota-fiscal-000820-metalurgica-ficticia-do-vale.pdf"))
}

// The server does not answer while the screen is captured
const sending = async (page: Page) => {
  await page.route(uploadUrl, () => {})
  await give(page)
  await expect(page.getByRole("status").first()).toContainText("Enviando")
}

const refused = async (page: Page) => {
  await page.route(uploadUrl, (route) =>
    route.fulfill({ status: 403, json: unsafe }),
  )
  await give(page)
  await expect(page.getByRole("alert")).toContainText("foi recusado")
}

// A sheet as a person of a role opens it. With "confirm", after the press on the
// button, and the words that show what became of it
const columns =
  (
    answer: Case,
    role: "reviewer" | "sender",
    decide?: (route: Route, now: { answer: Case }) => unknown,
    text?: string,
  ) =>
  async (page: Page) => {
    const now = { answer }
    await serveColumns(page, now, (route) => decide?.(route, now))
    await serveUser(page, role)
    await caseOpened(page, answer)
    await see(page, "Colunas desta planilha")
    if (decide) await press(page, "Confirmar colunas")
    if (text) await see(page, text)
  }

const columnsChanged = (route: Route, now: { answer: Case }) => {
  now.answer = columnsConfirmed
  return refuse(route, "data_changed")
}

type Go = (page: Page) => Promise<unknown>

// The one list of captures (page, state, role, how to reach it): a new screen
// adds a line here
export const shots: [string, string, "guest" | "admin", Go][] = [
  ["login", "empty", "guest", login],
  ["login", "errors", "guest", loginErrors],
  ["users", "list", "admin", users],
  ["users", "focus", "admin", usersFocus],
  ["users", "add", "admin", userAdd],
  ["users", "add-approver", "admin", userAddApprover],
  ["users", "edit-approver", "admin", userEditApprover],
  ["users", "delete", "admin", userDelete],
  ["settings", "profile", "admin", profile],
  ["settings", "password", "admin", password],
  ["parts", "all", "admin", parts],
  ["parts", "grey", "admin", partsGrey],
  ["document", "812-blocked", "admin", casePage(answers.blocked)],
  ["document", "812-paper", "admin", paperFromValue],
  // With no explanation: "812-blocked" above
  ["document", "explained-code", "admin", casePage(answers.byCode)],
  ["document", "explained-model", "admin", casePage(answers.byModel)],
  ["document", "explained-english", "admin", inEnglish(answers.byCode)],
  ["document", "price-not-kept", "admin", casePage(answers.priceNotKept)],
  ["document", "paper-failed", "admin", paperFailed],
  ["document", "mixed-findings", "admin", casePage(answers.mixed)],
  ["document", "819-waiting", "admin", casePage(answers.waiting)],
  ["document", "819-posted", "admin", casePage(answers.posted)],
  ["document", "reading", "admin", casePage(answers.reading)],
  ["document", "hidden-text", "admin", casePage(answers.hiddenText)],
  ["document", "model-error", "admin", casePage(answers.modelError)],
  ["document", "not-found", "admin", documentMissing],
  ["document", "approve-ready", "admin", casePage(toApprove)],
  ["document", "approve-ready-window", "admin", casePage(toApprove)],
  ["document", "approve-ready-grey-window", "admin", readyGrey],
  ["document", "approve-ready-end-window", "admin", readyAtEnd],
  ["document", "approving-window", "admin", decided(() => {}, "Aprovando…")],
  [
    "document",
    "approve-posted-window",
    "admin",
    decided(posted, "Aprovação registrada."),
  ],
  [
    "document",
    "approve-refused-window",
    "admin",
    decided(aboveLimit, "O total passa do seu limite de aprovação"),
  ],
  [
    "document",
    "approve-refused-grey-window",
    "admin",
    decided(aboveLimit, "O total passa do seu limite de aprovação", true),
  ],
  [
    "document",
    "approve-data-changed-window",
    "admin",
    decided(dataChanged, "Os dados mudaram. Confira os novos valores"),
  ],
  [
    "document",
    "approve-no-answer-window",
    "admin",
    decided(
      (route) => route.abort(),
      "Esta é a situação atual do caso: Aguardando aprovação.",
    ),
  ],
  ["document", "approve-no-action", "admin", casePage(answers.waiting)],
  ["document", "decide-approver-window", "admin", casePage(toDecide)],
  ["document", "decide-reviewer-window", "admin", casePage(toReview)],
  ["document", "decide-dialog-window", "admin", asking(toDecide, "Rejeitar")],
  ["document", "decide-dialog-error-window", "admin", reasonMissing],
  [
    "document",
    "decide-rejected-window",
    "admin",
    reasonSent(
      toDecide,
      "Rejeitar",
      decidedAs(toDecide, "rejected"),
      "Rejeição registrada.",
    ),
  ],
  [
    "document",
    "decide-refused-window",
    "admin",
    reasonSent(
      toDecide,
      "Devolver",
      decidedAs(toDecide, "rejected"),
      "O documento não está mais nesta etapa",
      "wrong_status",
    ),
  ],
  [
    "document",
    "decide-passed-window",
    "admin",
    reasonSent(
      toReview,
      "Encaminhar ao aprovador",
      decidedAs(toReview, "waiting_approval"),
      "Encaminhamento ao aprovador registrado.",
    ),
  ],
  ["document", "mark-number-window", "admin", markOn("000812")],
  ["document", "mark-cnpj-window", "admin", markOn(cnpj)],
  ["document", "mark-number-grey-window", "admin", markOn("000812", true)],
  ["document", "mark-cnpj-grey-window", "admin", markOn(cnpj, true)],
  ["document", "sheet-waiting", "admin", casePage(sheets.waiting)],
  ["document", "sheet-unclear", "admin", casePage(sheets.unclear)],
  ["document", "sheet-no-line", "admin", casePage(sheets.empty)],
  ["document", "sheet-long", "admin", casePage(sheets.long)],
  ["document", "columns-proposal", "admin", columns(toConfirm, "reviewer")],
  [
    "document",
    "columns-sending",
    "admin",
    columns(toConfirm, "reviewer", () => {}, "Confirmando…"),
  ],
  [
    "document",
    "columns-refused",
    "admin",
    columns(
      toConfirm,
      "reviewer",
      (route) => refuse(route, "not_allowed"),
      "Estas colunas não podem ser confirmadas. Devolva a planilha ou encaminhe-a com um motivo.",
    ),
  ],
  [
    "document",
    "columns-data-changed",
    "admin",
    columns(
      toConfirm,
      "reviewer",
      columnsChanged,
      "Colunas confirmadas: código A, descrição B, quantidade C.",
    ),
  ],
  [
    "document",
    "columns-no-supplier",
    "admin",
    columns(columnsNoSupplier, "reviewer"),
  ],
  [
    "document",
    "columns-confirmed",
    "admin",
    columns(columnsConfirmed, "reviewer"),
  ],
  [
    "document",
    "columns-not-reviewer",
    "admin",
    columns(sheets.waiting, "sender"),
  ],
  // The whole page, with every line; then what stands in view
  [
    "document",
    "history",
    "admin",
    historyShown("Documento recebido", { scroll: false }),
  ],
  [
    "document",
    "history-end-window",
    "admin",
    historyShown("Documento recebido"),
  ],
  [
    "document",
    "history-failed-window",
    "admin",
    historyShown("Não foi possível carregar o histórico.", { failing: true }),
  ],
  ["queue", "full", "admin", queue(full, "Nota fiscal 000810")],
  ["queue", "edges", "admin", queue(edges, "Nota fiscal 000827")],
  ["queue", "empty", "admin", queue(empty, "Nenhum documento na fila")],
  ["queue", "server-error", "admin", queueError],
  ["queue", "full-grey", "admin", queueGrey],
  ["queue", "sender", "admin", sender],
  [
    "queue",
    "approver",
    "admin",
    queueAs("approver", full, "Nota fiscal 000810"),
  ],
  ["queue", "sending", "admin", sending],
  ["queue", "refused", "admin", refused],
  [
    "queue",
    "sender-empty",
    "admin",
    queueAs("sender", empty, "Nenhum documento na fila"),
  ],
]
