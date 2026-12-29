import { expect, test } from "@playwright/test"

import { queueUrl, row, sixty } from "./answers/queue"

test("The queue follows the server, and says why a case waits", async ({
  page,
}) => {
  let answered = 0
  await page.route(queueUrl, (route) => {
    const checking = answered++ === 0
    const items = [
      row(1, {
        status: checking ? "checking" : "waiting_review",
        reasons: [{ rule: "K6", reason: "total_above_tolerance" }],
      }),
    ]
    return route.fulfill({
      json: { items, total: 1, page: 1, page_size: 25 },
    })
  })
  await page.goto("/")
  const found = page.getByRole("row").filter({ hasText: "000801" })
  const reason = "O total faturado passa do pedido além da tolerância"

  await expect(found).toContainText("Em conferência")
  await expect(found).not.toContainText(reason)
  // No reload: the next answer of the server changes the row
  await expect(found).toContainText("Aguardando revisão", { timeout: 10000 })
  await expect(found).toContainText(reason)
})

test("Going back from a document returns to the same page of the queue", async ({
  page,
}) => {
  await page.route(queueUrl, (route) => {
    const asked = new URL(route.request().url()).searchParams.get("page")
    return route.fulfill({ json: sixty(Number(asked ?? 1)) })
  })
  await page.route("**/api/v1/cases/*-*", (route) =>
    route.fulfill({ status: 403, json: { code: "not_found", detail: "" } }),
  )
  await page.goto("/")
  await page.getByRole("button", { name: "Próxima página" }).click()
  await expect(page).toHaveURL(/\?page=2$/)
  await expect(
    page.getByRole("link", { name: "Fila", exact: true }),
  ).toHaveAttribute("data-status", "active")

  // The first document of the second page, by keyboard
  const link = page.getByRole("link", { name: "Nota fiscal 000925" })
  await link.press("Enter")
  await expect(page).toHaveURL(new RegExp(`/cases/${row(125).id}$`))
  await page.goBack()
  await expect(page).toHaveURL(/\?page=2$/)
  await expect(link).toBeVisible()

  // A page that is no longer there gives way to the last one
  await page.goto("/?page=9")
  await expect(page).toHaveURL(/\?page=3$/)
})

for (const written of ["0", "abc"]) {
  test(`An address with page=${written} shows the first page`, async ({
    page,
  }) => {
    const asked: (string | null)[] = []
    await page.route(queueUrl, (route) => {
      asked.push(new URL(route.request().url()).searchParams.get("page"))
      return route.fulfill({ json: sixty(1) })
    })
    await page.goto(`/?page=${written}`)

    await expect(
      page.getByRole("link", { name: "Nota fiscal 000900" }),
    ).toBeVisible()
    expect([...new Set(asked)]).toEqual(["1"])
  })
}

test("A new login sees nothing that was loaded for the one before", async ({
  page,
}) => {
  // Every answer is fixed: the server never sees the invented token
  let second = false
  await page.route("**/api/v1/login/access-token", (route) => {
    second = true
    return route.fulfill({
      json: { access_token: "invented-token", token_type: "bearer" },
    })
  })
  await page.route("**/api/v1/users/me", (route) => {
    const full_name = second ? "Bruno Modelo" : "Ana Exemplo"
    return route.fulfill({
      json: { id: row(1).id, email: "person@example.com", full_name },
    })
  })
  await page.route(queueUrl, (route) => {
    if (second) return route.fulfill({ status: 500 })
    const json = { items: [row(1)], total: 1, page: 1, page_size: 25 }
    return route.fulfill({ json })
  })
  const found = page.getByRole("row").filter({ hasText: "000801" })
  await page.goto("/")
  await expect(found).toBeVisible()

  // From here on no page load, which would empty the memory by itself
  await page.getByTestId("user-menu").click()
  await page.getByRole("menuitem", { name: "Sair" }).click()
  await page.getByTestId("email-input").fill("bruno.modelo@example.com")
  await page.getByTestId("password-input").fill("invented-password")
  await page.getByRole("button", { name: "Entrar" }).click()

  await expect(page.getByText("Não foi possível carregar a fila")).toBeVisible()
  await expect(found).toHaveCount(0)
})
