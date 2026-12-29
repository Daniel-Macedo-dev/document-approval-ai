import { createHmac } from "node:crypto"
import { expect, type Page, type Route, test } from "@playwright/test"
import { UsersService } from "../src/client"
import { firstSuperuser, firstSuperuserPassword, secretKey } from "./config.ts"
import {
  createUser,
  deleteUser,
  superuserToken,
  switchOffUser,
} from "./utils/adminApi.ts"
import { baseURL } from "./utils/baseUrl.ts"
import { randomEmail, randomPassword } from "./utils/random.ts"

test.use({ storageState: { cookies: [], origins: [] } })

const fillForm = async (page: Page, email: string, password: string) => {
  await page.getByTestId("email-input").fill(email)
  await page.getByTestId("password-input").fill(password)
}

const verifyInput = async (page: Page, testId: string) => {
  const input = page.getByTestId(testId)
  await expect(input).toBeVisible()
  await expect(input).toHaveText("")
  await expect(input).toBeEditable()
}

test("Inputs are visible, empty and editable", async ({ page }) => {
  await page.goto("/login")

  await verifyInput(page, "email-input")
  await verifyInput(page, "password-input")
})

test("Log In button is visible", async ({ page }) => {
  await page.goto("/login")

  await expect(page.getByRole("button", { name: "Entrar" })).toBeVisible()
})

test("Log in with valid email and password ", async ({ page }) => {
  await page.goto("/login")

  await fillForm(page, firstSuperuser, firstSuperuserPassword)
  await page.getByRole("button", { name: "Entrar" }).click()

  await page.waitForURL("/")

  await expect(page.getByText("Que bom ter você de volta.")).toBeVisible()
})

test("Log in with invalid email", async ({ page }) => {
  await page.goto("/login")

  await fillForm(page, "invalidemail", firstSuperuserPassword)
  await page.getByRole("button", { name: "Entrar" }).click()

  await expect(page.getByText("Endereço de e-mail inválido")).toBeVisible()
})

test("Log in with invalid password", async ({ page }) => {
  const password = randomPassword()

  await page.goto("/login")
  await fillForm(page, firstSuperuser, password)
  await page.getByRole("button", { name: "Entrar" }).click()

  await expect(page.getByText("E-mail ou senha incorretos")).toBeVisible()
})

test("Successful log out", async ({ page }) => {
  await page.goto("/login")

  await fillForm(page, firstSuperuser, firstSuperuserPassword)
  await page.getByRole("button", { name: "Entrar" }).click()

  await page.waitForURL("/")

  await expect(page.getByText("Que bom ter você de volta.")).toBeVisible()

  await page.getByTestId("user-menu").click()
  await page.getByRole("menuitem", { name: "Sair" }).click()
  await page.waitForURL("/login")
})

test("Logged-out user cannot access protected routes", async ({ page }) => {
  await page.goto("/login")

  await fillForm(page, firstSuperuser, firstSuperuserPassword)
  await page.getByRole("button", { name: "Entrar" }).click()

  await page.waitForURL("/")

  await expect(page.getByText("Que bom ter você de volta.")).toBeVisible()

  await page.getByTestId("user-menu").click()
  await page.getByRole("menuitem", { name: "Sair" }).click()
  await page.waitForURL("/login")

  await page.goto("/settings")
  await page.waitForURL("/login")
})

test("Redirects to /login when token is wrong", async ({ page }) => {
  await page.goto("/settings")
  await expect(page.getByTestId("email-input")).toBeVisible()
  await page.evaluate(() => {
    localStorage.setItem("access_token", "invalid_token")
  })
  await page.goto("/settings")
  await page.waitForURL("/login")
  await expect(page).toHaveURL("/login")
})

const signToken = (claims: { sub: string; exp: number }) => {
  const encode = (value: object) =>
    Buffer.from(JSON.stringify(value)).toString("base64url")
  const body = `${encode({ alg: "HS256", typ: "JWT" })}.${encode(claims)}`
  const signature = createHmac("sha256", secretKey)
    .update(body)
    .digest("base64url")
  return `${body}.${signature}`
}

const superuserId = async (): Promise<string> => {
  const [, claims] = (await superuserToken()).split(".")
  return JSON.parse(Buffer.from(claims, "base64url").toString()).sub
}

const expectLoggedOut = async (page: Page) => {
  await expect(page).toHaveURL("/login")
  expect(
    await page.evaluate(() => localStorage.getItem("access_token")),
  ).toBeNull()
}

test("Redirects to /login when token has expired", async ({ page }) => {
  const sub = await superuserId()
  const now = Math.floor(Date.now() / 1000)
  const openSettingsWith = async (token: string) => {
    await page.evaluate((value) => {
      localStorage.setItem("access_token", value)
    }, token)
    await page.goto("/settings")
  }
  await page.goto("/login")
  await expect(page.getByTestId("email-input")).toBeVisible()

  // Control: a token signed here is accepted while it has not expired
  await openSettingsWith(signToken({ sub, exp: now + 60 }))
  await expect(
    page.getByRole("heading", { name: "Configurações" }),
  ).toBeVisible()

  await openSettingsWith(signToken({ sub, exp: now - 60 }))
  await page.waitForURL("/login")
})

test("An expired login on the Admin page goes to /login", async ({ page }) => {
  const sub = await superuserId()
  const expired = signToken({ sub, exp: Math.floor(Date.now() / 1000) - 60 })
  await page.goto("/login")
  await expect(page.getByTestId("email-input")).toBeVisible()
  await page.evaluate((value) => {
    localStorage.setItem("access_token", value)
  }, expired)

  await page.goto("/admin")

  await expectLoggedOut(page)
})

for (const [name, blank] of [
  ["empty", ""],
  ["only a space", " "],
]) {
  for (const path of ["/", "/settings", "/admin"]) {
    test(`A stored login that is ${name} goes from ${path} to /login`, async ({
      page,
    }) => {
      await page.goto("/login")
      await expect(page.getByTestId("email-input")).toBeVisible()
      await page.evaluate((value) => {
        localStorage.setItem("access_token", value)
      }, blank)

      await page.goto(path)

      await expect(page).toHaveURL("/login")
      await expect(page.getByTestId("email-input")).toBeVisible()
    })
  }
}

test("A stored language that is not ours is taken as none", async ({
  page,
}) => {
  await page.goto("/login")
  await expect(page.getByTestId("email-input")).toBeVisible()
  await page.evaluate(() => {
    localStorage.setItem("language", "fr")
  })

  await page.reload()

  await expect(page.getByRole("button", { name: "Entrar" })).toBeVisible()
  await expect(page.locator("html")).toHaveAttribute("lang", "pt-BR")
})

const logInAsNewUser = async (page: Page) => {
  const email = randomEmail()
  const password = randomPassword()
  const user = await createUser({ email, password })

  await page.goto("/login")
  await fillForm(page, email, password)
  await page.getByRole("button", { name: "Entrar" }).click()
  await expect(page.getByText("Que bom ter você de volta.")).toBeVisible()

  return { id: user.id, email, password }
}

test("A switched-off user is sent to /login", async ({ page }) => {
  const { id, email, password } = await logInAsNewUser(page)

  await switchOffUser(id)
  await page.reload()

  await expectLoggedOut(page)

  // The login form sends no token, so it shows the reason and stays put
  await fillForm(page, email, password)
  await page.getByRole("button", { name: "Entrar" }).click()
  await expect(page.getByText("Usuário inativo")).toBeVisible()
})

test("A refused login in one tab keeps the login of another tab", async ({
  page,
  context,
}) => {
  const email = randomEmail()
  const password = randomPassword()
  const { id } = await createUser({ email, password })
  await switchOffUser(id)

  const otherTab = await context.newPage()
  await page.goto("/login")
  await otherTab.goto("/login")

  await fillForm(page, firstSuperuser, firstSuperuserPassword)
  await page.getByRole("button", { name: "Entrar" }).click()
  await page.waitForURL("/")

  await fillForm(otherTab, email, password)
  await otherTab.getByRole("button", { name: "Entrar" }).click()
  await expect(otherTab.getByText("Usuário inativo")).toBeVisible()

  await page.reload()
  await expect(page.getByText("Que bom ter você de volta.")).toBeVisible()
})

test("A late refusal of an old login keeps the newer one", async ({ page }) => {
  const sub = await superuserId()
  const expired = signToken({ sub, exp: Math.floor(Date.now() / 1000) - 60 })
  const newer = await superuserToken()
  const storeToken = (token: string) =>
    page.evaluate((value) => {
      localStorage.setItem("access_token", value)
    }, token)
  await page.goto("/login")
  // Once the form is up, the login page makes no request with the token below
  await expect(page.getByTestId("email-input")).toBeVisible()
  await storeToken(expired)

  // Hold the request that carries the old token
  let hold: (route: Route) => void
  const held = new Promise<Route>((resolve) => {
    hold = resolve
  })
  await page.route("**/api/v1/users/me", (route) => hold(route), { times: 1 })
  await page.goto("/settings")
  const oldRequest = await held

  // Another tab logs in before the old request is answered
  await storeToken(newer)
  await oldRequest.continue()

  await expect(
    page.getByRole("heading", { name: "Configurações" }),
  ).toBeVisible()
  expect(await page.evaluate(() => localStorage.getItem("access_token"))).toBe(
    newer,
  )
})

test("A form sent after another tab removed the login goes to /login", async ({
  page,
}) => {
  await logInAsNewUser(page)
  await page.goto("/settings")
  await page.getByRole("button", { name: "Editar" }).click()
  await page.getByLabel("Nome completo").fill("Another Name")

  // What another tab does when its own request is refused
  await page.evaluate(() => {
    localStorage.removeItem("access_token")
  })
  await page.getByRole("button", { name: "Salvar" }).click()

  await expectLoggedOut(page)
})

test("A deleted user is sent to /login", async ({ page }) => {
  const { id } = await logInAsNewUser(page)

  await deleteUser(id)
  await page.reload()

  await expectLoggedOut(page)
})

const setSuperuser = async (userId: string, isSuperuser: boolean) => {
  await UsersService.updateUser({
    baseURL,
    auth: await superuserToken(),
    path: { user_id: userId },
    body: { is_superuser: isSuperuser },
    throwOnError: true,
  })
}

test("A refused action keeps the person logged in", async ({ page }) => {
  const { id } = await logInAsNewUser(page)
  await setSuperuser(id, true)
  await page.goto("/admin")
  await page.getByRole("button", { name: "Novo usuário" }).click()

  // The page is already open when the person loses the right to use it
  await setSuperuser(id, false)
  const password = randomPassword()
  await page.getByPlaceholder("E-mail").fill(randomEmail())
  await page.getByPlaceholder("Senha").first().fill(password)
  await page.getByPlaceholder("Senha").last().fill(password)
  await page.getByRole("button", { name: "Salvar" }).click()

  await expect(
    page.getByText("Você não tem permissão para esta ação"),
  ).toBeVisible()
  await expect(page).toHaveURL("/admin")
  expect(
    await page.evaluate(() => localStorage.getItem("access_token")),
  ).not.toBeNull()
})
