import { expect, test } from "@playwright/test"

import { serveDecisions, toApprove } from "./answers/cases"
import { history } from "./answers/history"

test("A history that fails leaves the decision, and can be asked for again", async ({
  page,
}) => {
  const now = { answer: toApprove }
  // Never answered: the case is not loaded again, nor its history by itself
  const sent = await serveDecisions(page, now, () => {})
  let failing = true
  await page.route(`**/api/v1/cases/${toApprove.id}/history`, (route) =>
    failing
      ? route.fulfill({ status: 500, json: { detail: "Invented failure" } })
      : route.fulfill({ json: history }),
  )
  await page.goto(`/cases/${toApprove.id}`)
  const section = page.getByRole("region", { name: "Histórico" })
  await expect(section).toContainText("Não foi possível carregar o histórico.")

  const approve = page.getByRole("button", { name: "Aprovar", exact: true })
  await expect(approve).toBeEnabled()
  await approve.click()
  await expect.poll(() => sent.length).toBe(1)

  failing = false
  const retry = section.getByRole("button", { name: "Tentar novamente" })
  await retry.press("Enter")

  await expect(section.getByRole("row")).toHaveCount(history.length + 1)
  await expect(section).toContainText("Bruno Modelo")
})
