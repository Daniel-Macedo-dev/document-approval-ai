import { expect, type Page, test } from "@playwright/test"
import { firstSuperuser, firstSuperuserPassword } from "./config.ts"
import { createUser, readUsers, switchOffUser } from "./utils/adminApi"
import { randomEmail, randomPassword } from "./utils/random"
import { logInUser } from "./utils/user"

// The window gets the focus again, and the list is asked from the server
const refocus = async (page: Page) => {
  // A list loaded less than a second ago is not asked again, so try until it is
  await expect(async () => {
    const refreshed = page.waitForResponse(
      (response) => new URL(response.url()).pathname === "/api/v1/users/",
      { timeout: 1000 },
    )
    await page.evaluate(() => {
      document.dispatchEvent(new Event("visibilitychange", { bubbles: true }))
    })
    await refreshed
  }).toPass()
}

// Fills the first page with 10 users of this test, newest first, with the
// administrator on the second. Other tests create users at the same time, so the
// list the page gets is narrowed to these, which keeps every row in its place
const fullFirstPage = async (page: Page) => {
  const prefix = `paged_${Math.random().toString(36).substring(2, 9)}`
  const password = randomPassword()
  let count = 0
  const addUser = () =>
    createUser({ email: `${prefix}_${count++}@example.com`, password })

  const users = []
  while (users.length < 10) users.push(await addUser())

  await page.route(
    (url) => url.pathname === "/api/v1/users/",
    async (route) => {
      const response = await route.fetch()
      const body = await response.json()
      const data = body.data.filter(
        ({ email }: { email: string }) =>
          email.startsWith(prefix) || email === firstSuperuser,
      )
      await route.fulfill({ response, json: { ...body, data } })
    },
  )
  await page.goto("/admin")

  // The open dialog hides the table from roles, so rows are found by tag
  const rows = page.locator("tbody tr")
  const lastOnPage = users[0]
  await expect(rows).toHaveCount(10)
  await expect(rows.last()).toContainText(lastOnPage.email)

  // Someone else creates a user, so the last row moves to the second page
  const pushLastRowAway = async () => {
    const added = await addUser()
    await refocus(page)
    await expect(rows.filter({ hasText: added.email })).toHaveCount(1)
    await expect(rows.filter({ hasText: lastOnPage.email })).toHaveCount(0)
  }

  // What the server holds for the users of this test
  const stored = async () =>
    (await readUsers())
      .filter(({ email }) => email.startsWith(prefix))
      .sort((a, b) => a.email.localeCompare(b.email))

  return { lastOnPage, pushLastRowAway, stored }
}

test("Admin page is accessible and shows correct title", async ({ page }) => {
  await page.goto("/admin")
  await expect(page.getByRole("heading", { name: "Usuários" })).toBeVisible()
  await expect(page.getByText("Gerencie as contas e permissões")).toBeVisible()
})

test("Add User button is visible", async ({ page }) => {
  await page.goto("/admin")
  await expect(page.getByRole("button", { name: "Novo usuário" })).toBeVisible()
})

test.describe("Admin user management", () => {
  test("Create a new user successfully", async ({ page }) => {
    await page.goto("/admin")

    const email = randomEmail()
    const password = randomPassword()
    const fullName = "Test User Admin"

    await page.getByRole("button", { name: "Novo usuário" }).click()

    await page.getByPlaceholder("E-mail").fill(email)
    await page.getByPlaceholder("Nome completo").fill(fullName)
    await page.getByPlaceholder("Senha").first().fill(password)
    await page.getByPlaceholder("Senha").last().fill(password)

    await page.getByRole("button", { name: "Salvar" }).click()

    await expect(page.getByText("Usuário criado com sucesso")).toBeVisible()

    await expect(page.getByRole("dialog")).not.toBeVisible()

    const userRow = page.getByRole("row").filter({ hasText: email })
    await expect(userRow).toBeVisible()
  })

  test("Create a superuser", async ({ page }) => {
    await page.goto("/admin")

    const email = randomEmail()
    const password = randomPassword()

    await page.getByRole("button", { name: "Novo usuário" }).click()

    await page.getByPlaceholder("E-mail").fill(email)
    await page.getByPlaceholder("Senha").first().fill(password)
    await page.getByPlaceholder("Senha").last().fill(password)
    await page.getByLabel("É administrador?").check()
    await page.getByLabel("Está ativo?").check()

    await page.getByRole("button", { name: "Salvar" }).click()

    await expect(page.getByText("Usuário criado com sucesso")).toBeVisible()

    await expect(page.getByRole("dialog")).not.toBeVisible()

    const userRow = page.getByRole("row").filter({ hasText: email })
    await expect(userRow.getByText("Administrador")).toBeVisible()
  })

  test("Edit a user successfully", async ({ page }) => {
    await page.goto("/admin")

    const email = randomEmail()
    const password = randomPassword()
    const originalName = "Original Name"
    const updatedName = "Updated Name"

    await page.getByRole("button", { name: "Novo usuário" }).click()
    await page.getByPlaceholder("E-mail").fill(email)
    await page.getByPlaceholder("Nome completo").fill(originalName)
    await page.getByPlaceholder("Senha").first().fill(password)
    await page.getByPlaceholder("Senha").last().fill(password)
    await page.getByRole("button", { name: "Salvar" }).click()

    await expect(page.getByText("Usuário criado com sucesso")).toBeVisible()
    await expect(page.getByRole("dialog")).not.toBeVisible()

    const userRow = page.getByRole("row").filter({ hasText: email })
    await userRow.getByRole("button").click()

    await page.getByRole("menuitem", { name: "Editar usuário" }).click()

    await page.getByPlaceholder("Nome completo").fill(updatedName)
    await page.getByRole("button", { name: "Salvar" }).click()

    await expect(page.getByText("Usuário atualizado com sucesso")).toBeVisible()
    await expect(page.getByText(updatedName)).toBeVisible()
  })

  test("Open edit dialog keeps the typed text when the list refreshes", async ({
    page,
  }) => {
    const password = randomPassword()
    const other = await createUser({ email: randomEmail(), password })
    const edited = await createUser({ email: randomEmail(), password })
    await page.goto("/admin")

    const editedRow = page.getByRole("row").filter({ hasText: edited.email })
    await editedRow.getByRole("button").click()
    await page.getByRole("menuitem", { name: "Editar usuário" }).click()

    const dialog = page.getByRole("dialog", { name: "Editar usuário" })
    const fullName = dialog.getByPlaceholder("Nome completo")
    await fullName.fill("Typed but not saved")

    // Someone else changes another user, then the window gets the focus again
    await switchOffUser(other.id)
    await refocus(page)

    // The open dialog hides the table from roles, so the row is found by tag
    await expect(
      page.locator("tr").filter({ hasText: other.email }),
    ).toContainText("Inativo")
    await expect(fullName).toHaveValue("Typed but not saved")

    // Closing gives the focus back to the row, and the next dialog starts afresh
    await dialog.getByRole("button", { name: "Cancelar" }).click()
    const rowButton = editedRow.getByRole("button")
    await expect(rowButton).toBeFocused()
    await rowButton.click()
    await page.getByRole("menuitem", { name: "Editar usuário" }).click()
    await expect(fullName).toHaveValue("Original Full Name")
  })

  test("Delete a user successfully", async ({ page }) => {
    await page.goto("/admin")

    const email = randomEmail()
    const password = randomPassword()

    await page.getByRole("button", { name: "Novo usuário" }).click()
    await page.getByPlaceholder("E-mail").fill(email)
    await page.getByPlaceholder("Senha").first().fill(password)
    await page.getByPlaceholder("Senha").last().fill(password)
    await page.getByRole("button", { name: "Salvar" }).click()

    await expect(page.getByText("Usuário criado com sucesso")).toBeVisible()

    await expect(page.getByRole("dialog")).not.toBeVisible()

    const userRow = page.getByRole("row").filter({ hasText: email })
    await userRow.getByRole("button").click()

    await page.getByRole("menuitem", { name: "Excluir usuário" }).click()

    await page.getByRole("button", { name: "Excluir" }).click()

    await expect(page.getByText("O usuário foi excluído")).toBeVisible()

    await expect(
      page.getByRole("row").filter({ hasText: email }),
    ).not.toBeVisible()
  })

  test("Cancel user creation", async ({ page }) => {
    await page.goto("/admin")

    await page.getByRole("button", { name: "Novo usuário" }).click()
    await page.getByPlaceholder("E-mail").fill("test@example.com")

    await page.getByRole("button", { name: "Cancelar" }).click()

    await expect(page.getByRole("dialog")).not.toBeVisible()
  })

  test("Email is required and must be valid", async ({ page }) => {
    await page.goto("/admin")

    await page.getByRole("button", { name: "Novo usuário" }).click()

    await page.getByPlaceholder("E-mail").fill("invalid-email")
    await page.getByPlaceholder("E-mail").blur()

    await expect(page.getByText("Endereço de e-mail inválido")).toBeVisible()
  })

  test("Password must be at least 8 characters", async ({ page }) => {
    await page.goto("/admin")

    await page.getByRole("button", { name: "Novo usuário" }).click()

    await page.getByPlaceholder("E-mail").fill(randomEmail())
    await page.getByPlaceholder("Senha").first().fill("short")
    await page.getByPlaceholder("Senha").last().fill("short")
    await page.getByRole("button", { name: "Salvar" }).click()

    await expect(
      page.getByText("A senha deve ter pelo menos 8 caracteres"),
    ).toBeVisible()
  })

  test("A full name longer than the server takes is explained", async ({
    page,
  }) => {
    await page.goto("/admin")

    await page.getByRole("button", { name: "Novo usuário" }).click()

    const fullName = page.getByPlaceholder("Nome completo")
    await fullName.fill("a".repeat(256))
    await fullName.blur()

    await expect(page.getByText("Use no máximo 255 caracteres")).toBeVisible()
  })

  test("Passwords must match", async ({ page }) => {
    await page.goto("/admin")

    await page.getByRole("button", { name: "Novo usuário" }).click()

    await page.getByPlaceholder("E-mail").fill(randomEmail())
    await page.getByPlaceholder("Senha").first().fill(randomPassword())
    await page.getByPlaceholder("Senha").last().fill("different12345")
    await page.getByPlaceholder("Senha").last().blur()

    await expect(page.getByText("As senhas não coincidem")).toBeVisible()
  })
})

test.describe("A dialog whose row leaves the page", () => {
  // One at a time, so that fewer users are created while other tests look. Each
  // creates a page of users first, which is slow on a busy machine
  test.describe.configure({ mode: "default", timeout: 60_000 })

  test("Edit stays open and saves the user it was opened for", async ({
    page,
  }) => {
    const { lastOnPage, pushLastRowAway, stored } = await fullFirstPage(page)
    const newName = `Renamed ${lastOnPage.email}`

    await page
      .getByRole("button", { name: `Ações para ${lastOnPage.email}` })
      .click()
    await page.getByRole("menuitem", { name: "Editar usuário" }).click()
    const dialog = page.getByRole("dialog", { name: "Editar usuário" })
    const fullName = dialog.getByPlaceholder("Nome completo")
    await fullName.fill(newName)

    await pushLastRowAway()
    await expect(dialog).toBeVisible()
    await expect(fullName).toHaveValue(newName)

    const before = await stored()
    await dialog.getByRole("button", { name: "Salvar" }).click()
    await expect(page.getByText("Usuário atualizado com sucesso")).toBeVisible()
    await expect(page.getByRole("dialog")).not.toBeVisible()

    expect(await stored()).toEqual(
      before.map((user) =>
        user.id === lastOnPage.id ? { ...user, full_name: newName } : user,
      ),
    )
  })

  test("Delete stays open and deletes the user it was opened for", async ({
    page,
  }) => {
    const { lastOnPage, pushLastRowAway, stored } = await fullFirstPage(page)

    await page
      .getByRole("button", { name: `Ações para ${lastOnPage.email}` })
      .click()
    await page.getByRole("menuitem", { name: "Excluir usuário" }).click()
    const dialog = page.getByRole("dialog", { name: "Excluir usuário" })
    await expect(dialog).toBeVisible()

    await pushLastRowAway()
    await expect(dialog).toBeVisible()

    const before = await stored()
    await dialog.getByRole("button", { name: "Excluir" }).click()
    await expect(page.getByText("O usuário foi excluído")).toBeVisible()
    await expect(page.getByRole("dialog")).not.toBeVisible()

    expect(await stored()).toEqual(
      before.filter((user) => user.id !== lastOnPage.id),
    )
  })
})

test.describe("Admin page access control", () => {
  test.use({ storageState: { cookies: [], origins: [] } })

  test("Non-superuser cannot access admin page", async ({ page }) => {
    const email = randomEmail()
    const password = randomPassword()

    await createUser({ email, password })
    await logInUser(page, email, password)

    await page.goto("/admin")

    await expect(
      page.getByRole("heading", { name: "Usuários" }),
    ).not.toBeVisible()
    await expect(page).not.toHaveURL(/\/admin/)
  })

  test("Superuser can access admin page", async ({ page }) => {
    await logInUser(page, firstSuperuser, firstSuperuserPassword)

    await page.goto("/admin")

    await expect(page.getByRole("heading", { name: "Usuários" })).toBeVisible()
  })
})
