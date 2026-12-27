import { createHmac } from "node:crypto"
import { expect, type Page, test } from "@playwright/test"
import { UsersService } from "../src/client"
import { firstSuperuser, firstSuperuserPassword, secretKey } from "./config.ts"
import {
  createUser,
  deleteUser,
  superuserToken,
  switchOffUser,
} from "./utils/adminApi.ts"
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

  await expect(page.getByRole("button", { name: "Log In" })).toBeVisible()
})

test("Log in with valid email and password ", async ({ page }) => {
  await page.goto("/login")

  await fillForm(page, firstSuperuser, firstSuperuserPassword)
  await page.getByRole("button", { name: "Log In" }).click()

  await page.waitForURL("/")

  await expect(
    page.getByText("Welcome back, nice to see you again!"),
  ).toBeVisible()
})

test("Log in with invalid email", async ({ page }) => {
  await page.goto("/login")

  await fillForm(page, "invalidemail", firstSuperuserPassword)
  await page.getByRole("button", { name: "Log In" }).click()

  await expect(page.getByText("Invalid email address")).toBeVisible()
})

test("Log in with invalid password", async ({ page }) => {
  const password = randomPassword()

  await page.goto("/login")
  await fillForm(page, firstSuperuser, password)
  await page.getByRole("button", { name: "Log In" }).click()

  await expect(page.getByText("Incorrect email or password")).toBeVisible()
})

test("Successful log out", async ({ page }) => {
  await page.goto("/login")

  await fillForm(page, firstSuperuser, firstSuperuserPassword)
  await page.getByRole("button", { name: "Log In" }).click()

  await page.waitForURL("/")

  await expect(
    page.getByText("Welcome back, nice to see you again!"),
  ).toBeVisible()

  await page.getByTestId("user-menu").click()
  await page.getByRole("menuitem", { name: "Log out" }).click()
  await page.waitForURL("/login")
})

test("Logged-out user cannot access protected routes", async ({ page }) => {
  await page.goto("/login")

  await fillForm(page, firstSuperuser, firstSuperuserPassword)
  await page.getByRole("button", { name: "Log In" }).click()

  await page.waitForURL("/")

  await expect(
    page.getByText("Welcome back, nice to see you again!"),
  ).toBeVisible()

  await page.getByTestId("user-menu").click()
  await page.getByRole("menuitem", { name: "Log out" }).click()
  await page.waitForURL("/login")

  await page.goto("/settings")
  await page.waitForURL("/login")
})

test("Redirects to /login when token is wrong", async ({ page }) => {
  await page.goto("/settings")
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

  // Control: a token signed here is accepted while it has not expired
  await openSettingsWith(signToken({ sub, exp: now + 60 }))
  await expect(
    page.getByRole("heading", { name: "User Settings" }),
  ).toBeVisible()

  await openSettingsWith(signToken({ sub, exp: now - 60 }))
  await page.waitForURL("/login")
})

test("An expired login on the Admin page goes to /login", async ({ page }) => {
  const sub = await superuserId()
  const expired = signToken({ sub, exp: Math.floor(Date.now() / 1000) - 60 })
  await page.goto("/login")
  await page.evaluate((value) => {
    localStorage.setItem("access_token", value)
  }, expired)

  await page.goto("/admin")

  await expectLoggedOut(page)
})

const logInAsNewUser = async (page: Page) => {
  const email = randomEmail()
  const password = randomPassword()
  const user = await createUser({ email, password })

  await page.goto("/login")
  await fillForm(page, email, password)
  await page.getByRole("button", { name: "Log In" }).click()
  await expect(
    page.getByText("Welcome back, nice to see you again!"),
  ).toBeVisible()

  return { id: user.id, email, password }
}

test("A switched-off user is sent to /login", async ({ page }) => {
  const { id, email, password } = await logInAsNewUser(page)

  await switchOffUser(id)
  await page.reload()

  await expectLoggedOut(page)

  // The login form sends no token, so it shows the reason and stays put
  await fillForm(page, email, password)
  await page.getByRole("button", { name: "Log In" }).click()
  await expect(page.getByText("Inactive user")).toBeVisible()
})

test("A deleted user is sent to /login", async ({ page }) => {
  const { id } = await logInAsNewUser(page)

  await deleteUser(id)
  await page.reload()

  await expectLoggedOut(page)
})

const setSuperuser = async (userId: string, isSuperuser: boolean) => {
  await UsersService.updateUser({
    baseURL: process.env.PLAYWRIGHT_BASE_URL,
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
  await page.getByRole("button", { name: "Add User" }).click()

  // The page is already open when the person loses the right to use it
  await setSuperuser(id, false)
  const password = randomPassword()
  await page.getByPlaceholder("Email").fill(randomEmail())
  await page.getByPlaceholder("Password").first().fill(password)
  await page.getByPlaceholder("Password").last().fill(password)
  await page.getByRole("button", { name: "Save" }).click()

  await expect(
    page.getByText("The user doesn't have enough privileges"),
  ).toBeVisible()
  await expect(page).toHaveURL("/admin")
  expect(
    await page.evaluate(() => localStorage.getItem("access_token")),
  ).not.toBeNull()
})
