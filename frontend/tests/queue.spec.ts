import { expect, test } from "@playwright/test"

import { queueUrl, row } from "./answers/queue"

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
