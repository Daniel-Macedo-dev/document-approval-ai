import { expect, type Page, test } from "@playwright/test"
import { firstSuperuser, firstSuperuserPassword } from "./config.ts"
import {
  changeUser,
  createUser,
  readUsers,
  switchOffUser,
  userToken,
} from "./utils/adminApi"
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

// Other tests create users at the same time, which moves rows to the next page,
// so the list the page gets is narrowed to the users of one test
const narrowList = (page: Page, isMine: (email: string) => boolean) =>
  page.route(
    (url) => url.pathname === "/api/v1/users/",
    async (route) => {
      // The same address creates a user
      if (route.request().method() !== "GET") return route.fallback()
      const response = await route.fetch()
      const body = await response.json()
      const data = body.data.filter(({ email }: { email: string }) =>
        isMine(email),
      )
      await route.fulfill({ response, json: { ...body, data } })
    },
  )

// The page may still be asking for the list when a test ends, and the handler
// of narrowList would then fail a test that had passed
test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "ignoreErrors" })
})

const openEdit = async (page: Page, email: string) => {
  const userRow = page.getByRole("row").filter({ hasText: email })
  await userRow.getByRole("button").click()
  await page.getByRole("menuitem", { name: "Editar usuário" }).click()
}

// Saves the open edit dialog and gives what was sent
const saveEdit = async (page: Page) => {
  const sent = page.waitForRequest((request) => request.method() === "PATCH")
  await page.getByRole("button", { name: "Salvar" }).click()
  const request = await sent
  await expect(page.getByText("Usuário atualizado com sucesso")).toBeVisible()
  return request.postDataJSON()
}

// Fills the first page with 10 users of this test, newest first, with the
// administrator on the second, which keeps every row in its place
const fullFirstPage = async (page: Page) => {
  const prefix = `paged_${Math.random().toString(36).substring(2, 9)}`
  const password = randomPassword()
  let count = 0
  const addUser = () =>
    createUser({ email: `${prefix}_${count++}@example.com`, password })

  const users = []
  while (users.length < 10) users.push(await addUser())

  await narrowList(
    page,
    (email) => email.startsWith(prefix) || email === firstSuperuser,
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

  test("Create an administrator", async ({ page }) => {
    const email = randomEmail()
    const password = randomPassword()
    await narrowList(page, (listed) => listed === email)
    await page.goto("/admin")

    await page.getByRole("button", { name: "Novo usuário" }).click()

    await page.getByPlaceholder("E-mail").fill(email)
    await page.getByPlaceholder("Senha").first().fill(password)
    await page.getByPlaceholder("Senha").last().fill(password)
    await page.getByLabel("Papel").click()
    await page.getByRole("option", { name: "Administrador" }).click()

    await page.getByRole("button", { name: "Salvar" }).click()

    await expect(page.getByText("Usuário criado com sucesso")).toBeVisible()

    await expect(page.getByRole("dialog")).not.toBeVisible()

    const userRow = page.getByRole("row").filter({ hasText: email })
    await expect(userRow.getByText("Administrador")).toBeVisible()
  })

  test("Only an approver has a level, and it must be chosen", async ({
    page,
  }) => {
    const email = randomEmail()
    const password = randomPassword()
    await narrowList(page, (listed) => listed === email)
    await page.goto("/admin")

    await page.getByRole("button", { name: "Novo usuário" }).click()
    await expect(page.getByLabel("Está ativo?")).toBeChecked()
    await expect(page.getByLabel("Alçada")).toHaveCount(0)

    await page.getByPlaceholder("E-mail").fill(email)
    await page.getByPlaceholder("Senha", { exact: true }).fill(password)
    await page.getByPlaceholder("Confirmar senha").fill(password)
    await page.getByLabel("Papel").click()
    await page.getByRole("option", { name: "Aprovador" }).click()
    await page.getByRole("button", { name: "Salvar" }).click()
    await expect(page.getByText("Escolha a alçada do aprovador")).toBeVisible()

    await page.getByLabel("Alçada").click()
    await page.getByRole("option", { name: "Nível 2" }).click()
    await page.getByRole("button", { name: "Salvar" }).click()

    const userRow = page.getByRole("row").filter({ hasText: email })
    await expect(userRow.getByText("Aprovador, nível 2")).toBeVisible()

    // Saving something else keeps the role and the level
    const edit = async () => {
      await userRow.getByRole("button").click()
      await page.getByRole("menuitem", { name: "Editar usuário" }).click()
    }
    await edit()
    await expect(page.getByLabel("Papel")).toHaveText("Aprovador")
    await expect(page.getByLabel("Alçada")).toHaveText("Nível 2")
    await page.getByPlaceholder("Nome completo").fill("Approver Example")
    await page.getByRole("button", { name: "Salvar" }).click()
    await expect(userRow.getByText("Approver Example")).toBeVisible()
    await expect(userRow.getByText("Aprovador, nível 2")).toBeVisible()

    // Another role takes the level away
    await edit()
    await page.getByLabel("Papel").click()
    await page.getByRole("option", { name: "Revisor" }).click()
    await expect(page.getByLabel("Alçada")).toHaveCount(0)
    await page.getByRole("button", { name: "Salvar" }).click()

    await expect(userRow.getByText("Revisor", { exact: true })).toBeVisible()
  })

  test("A dialog left open does not give back what was taken away", async ({
    page,
  }) => {
    const password = randomPassword()
    const { id, email } = await createUser({ email: randomEmail(), password })
    await changeUser(id, { role: "administrator" })
    await narrowList(page, (listed) => listed === email)
    await page.goto("/admin")
    await openEdit(page, email)

    // Another administrator changes, demotes and switches off meanwhile
    const newEmail = randomEmail()
    await changeUser(id, {
      email: newEmail,
      full_name: "Changed Elsewhere",
      role: "sender",
      is_active: false,
    })
    await page.getByPlaceholder("Nome completo").fill("Renamed Only")
    expect(await saveEdit(page)).toEqual({ full_name: "Renamed Only" })

    const stored = (await readUsers()).find((user) => user.id === id)
    expect(stored).toMatchObject({
      email: newEmail,
      full_name: "Renamed Only",
      role: "sender",
      is_active: false,
    })
  })

  test("A new role saved from an old dialog leaves the rest as it is now", async ({
    page,
  }) => {
    const password = randomPassword()
    const { id, email } = await createUser({ email: randomEmail(), password })
    // With no name, so that typing one and erasing it is no change
    await changeUser(id, { full_name: null })
    await narrowList(page, (listed) => listed === email)
    await page.goto("/admin")
    await openEdit(page, email)

    const newEmail = randomEmail()
    await changeUser(id, {
      email: newEmail,
      full_name: "Changed Elsewhere",
      is_active: false,
    })
    const fullName = page.getByPlaceholder("Nome completo")
    await fullName.fill("Typed and erased")
    await fullName.fill("")
    await page.getByLabel("Papel").click()
    await page.getByRole("option", { name: "Revisor" }).click()
    expect(await saveEdit(page)).toEqual({
      role: "reviewer",
      approval_level: null,
    })

    const stored = (await readUsers()).find((user) => user.id === id)
    expect(stored).toMatchObject({
      email: newEmail,
      full_name: "Changed Elsewhere",
      role: "reviewer",
      is_active: false,
    })
  })

  test("A double click on save sends one request", async ({ page }) => {
    const password = randomPassword()
    const { email } = await createUser({ email: randomEmail(), password })
    await narrowList(page, (listed) => listed === email)
    let release = () => {}
    const held = new Promise<void>((resolve) => {
      release = resolve
    })
    let sent = 0
    await page.route("**/api/v1/users/*", async (route) => {
      if (route.request().method() !== "PATCH") return route.fallback()
      sent += 1
      await held
      await route.continue()
    })
    await page.goto("/admin")
    await openEdit(page, email)

    await page.getByPlaceholder("Nome completo").fill("Saved Once")
    await page.getByRole("button", { name: "Salvar" }).dblclick()
    release()

    await expect(page.getByText("Usuário atualizado com sucesso")).toBeVisible()
    await expect(page.getByRole("dialog")).not.toBeVisible()
    expect(sent).toBe(1)
  })

  test("A double click sends one request when the answer comes between the clicks", async ({
    page,
  }) => {
    const password = randomPassword()
    const { email } = await createUser({ email: randomEmail(), password })
    await narrowList(page, (listed) => listed === email)
    let sent = 0
    await page.route("**/api/v1/users/*", (route) => {
      if (route.request().method() !== "PATCH") return route.fallback()
      sent += 1
      return route.fulfill({ status: 500 })
    })
    await page.goto("/admin")
    await openEdit(page, email)
    await page.getByPlaceholder("Nome completo").fill("Refused")

    // Slow enough for the button to be enabled again before the second click
    const save = page.getByRole("button", { name: "Salvar" })
    await save.dblclick({ delay: 200 })

    // A later click is a new try, and only the second request
    const answered = page.waitForResponse(
      (response) => response.request().method() === "PATCH",
    )
    await save.click()
    await answered
    expect(sent).toBe(2)
  })

  test("With no connection the dialog stays and says there was no answer", async ({
    page,
  }) => {
    const password = randomPassword()
    const { email } = await createUser({ email: randomEmail(), password })
    await narrowList(page, (listed) => listed === email)
    await page.goto("/admin")
    await openEdit(page, email)
    const fullName = page.getByPlaceholder("Nome completo")
    await fullName.fill("Typed Offline")

    await page.context().setOffline(true)
    try {
      await page.getByRole("button", { name: "Salvar" }).click()
      await expect(
        page.getByText(
          "O servidor não respondeu. Confira antes de tentar de novo.",
        ),
      ).toBeVisible()
      await expect(
        page.getByRole("dialog", { name: "Editar usuário" }),
      ).toBeVisible()
      await expect(fullName).toHaveValue("Typed Offline")
    } finally {
      await page.context().setOffline(false)
    }
  })

  test("Cancelling a deletion gives the focus back to the row", async ({
    page,
  }) => {
    const password = randomPassword()
    const { email } = await createUser({ email: randomEmail(), password })
    await narrowList(page, (listed) => listed === email)
    await page.goto("/admin")

    const rowButton = page
      .getByRole("row")
      .filter({ hasText: email })
      .getByRole("button")
    await rowButton.click()
    await page.getByRole("menuitem", { name: "Excluir usuário" }).click()
    const dialog = page.getByRole("dialog", { name: "Excluir usuário" })
    await dialog.getByRole("button", { name: "Cancelar" }).click()

    await expect(dialog).not.toBeVisible()
    await expect(rowButton).toBeFocused()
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

  test("A user with history is not deleted, and the screen says what to do", async ({
    page,
  }) => {
    const password = randomPassword()
    const { email } = await createUser({ email: randomEmail(), password })
    await narrowList(page, (listed) => listed === email)
    await page.route("**/api/v1/users/*", (route) => {
      if (route.request().method() !== "DELETE") return route.fallback()
      return route.fulfill({
        status: 403,
        json: {
          code: "has_history",
          detail:
            "This user has history and cannot be deleted. Switch the account off.",
        },
      })
    })
    await page.goto("/admin")

    const userRow = page.getByRole("row").filter({ hasText: email })
    await userRow.getByRole("button").click()
    await page.getByRole("menuitem", { name: "Excluir usuário" }).click()
    await page.getByRole("button", { name: "Excluir" }).click()

    await expect(
      page.getByText(
        "Este usuário tem histórico e não pode ser excluído. Ao editar o usuário, desmarque “Está ativo?”.",
      ),
    ).toBeVisible()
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

  test("An e-mail longer than the server takes is explained", async ({
    page,
  }) => {
    await page.goto("/admin")

    await page.getByRole("button", { name: "Novo usuário" }).click()

    const email = page.getByPlaceholder("E-mail")
    const tooLong = page.getByText("Use no máximo 255 caracteres")
    // 310 characters, in parts short enough for the address to be valid
    await email.fill(`a@${`${"b".repeat(60)}.`.repeat(5)}com`)
    await email.blur()
    await expect(tooLong).toBeVisible()
    await expect(page.getByText("Endereço de e-mail inválido")).toHaveCount(0)

    await email.fill(randomEmail())
    await email.blur()
    await expect(tooLong).toHaveCount(0)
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

test.describe("After logout", () => {
  test.use({ storageState: { cookies: [], origins: [] } })

  const person = async (name: string, role: "administrator" | "sender") => {
    const email = randomEmail()
    const password = randomPassword()
    const { id } = await createUser({ email, password })
    await changeUser(id, { full_name: name, role })
    return { name, email, password }
  }

  // Through the menu, which keeps the app loaded
  const logOut = async (page: Page) => {
    await page.getByTestId("user-menu").click()
    await page.getByRole("menuitem", { name: "Sair" }).click()
    await expect(page.getByTestId("email-input")).toBeVisible()
  }

  // The answer about who is logged in waits until the test lets it go
  const holdMe = async (page: Page) => {
    let release = () => {}
    const held = new Promise<void>((resolve) => {
      release = resolve
    })
    await page.route("**/api/v1/users/me", async (route) => {
      await held
      await route.continue()
    })
    return release
  }

  const expectNothingOf = async (
    page: Page,
    { name, email }: { name: string; email: string },
  ) => {
    await expect(page.locator("body")).not.toContainText(name)
    await expect(page.locator("body")).not.toContainText(email)
  }

  test("A new login in the same tab shows nothing of the person before", async ({
    page,
  }) => {
    const before = await person("Person Before", "administrator")
    const after = await person("Person After", "sender")
    await logInUser(page, before.email, before.password)
    await page.goto("/admin")
    await expect(page.getByRole("heading", { name: "Usuários" })).toBeVisible()
    await expect(page.getByTestId("user-menu")).toContainText(before.name)
    await logOut(page)

    const release = await holdMe(page)
    // Not logInUser: going to the address would load the app afresh
    await page.getByTestId("email-input").fill(after.email)
    await page.getByTestId("password-input").fill(after.password)
    await page.getByRole("button", { name: "Entrar" }).click()
    await expect(page.getByRole("heading", { name: "Fila" })).toBeVisible()
    await expectNothingOf(page, before)
    release()

    await page.getByTestId("user-menu").click()
    await expect(page.getByRole("menu")).toContainText(after.name)
    await expect(page.getByRole("menu")).toContainText(after.email)
    await expectNothingOf(page, before)
    await page.getByRole("menuitem", { name: "Configurações" }).click()
    await expect(page.getByRole("main")).toContainText(after.email)
    await expectNothingOf(page, before)
  })

  test("Going back after another tab logged in shows nothing of the person before", async ({
    page,
  }) => {
    const before = await person("Person Before", "sender")
    const after = await person("Person After", "sender")
    await logInUser(page, before.email, before.password)
    await expect(page.getByTestId("user-menu")).toContainText(before.name)
    await logOut(page)

    // Another tab logs in, then this one goes back without loading the app
    const token = await userToken(after.email, after.password)
    await page.evaluate(
      (value) => localStorage.setItem("access_token", value),
      token,
    )
    const release = await holdMe(page)
    await page.goBack()
    await expect(page.getByRole("heading", { name: "Fila" })).toBeVisible()
    await expectNothingOf(page, before)
    release()

    await expect(page.getByTestId("user-menu")).toContainText(after.name)
  })
})

test.describe("Admin page access control", () => {
  test.use({ storageState: { cookies: [], origins: [] } })

  test("A sender cannot access admin page", async ({ page }) => {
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

  test("An administrator can access admin page", async ({ page }) => {
    await logInUser(page, firstSuperuser, firstSuperuserPassword)

    await page.goto("/admin")

    await expect(page.getByRole("heading", { name: "Usuários" })).toBeVisible()
  })
})
