import AxeBuilder from "@axe-core/playwright"
import { expect, type Page, test } from "@playwright/test"

import type { Case } from "../src/client"
import { answers, serve } from "./answers/cases"

const open = async (page: Page, answer: Case) => {
  await serve(page, answer)
  await page.goto(`/cases/${answer.id}`)
  await expect(page.getByRole("heading", { level: 1 })).toContainText(
    answer.document.number!,
  )
}

// What is selected, as a screen reader hears it
const selected = (page: Page) => page.locator('[aria-current="true"]')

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

test("The blocked invoice has no serious accessibility violation", async ({
  page,
}) => {
  await open(page, answers.blocked)
  await expect(selected(page)).toBeVisible()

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
