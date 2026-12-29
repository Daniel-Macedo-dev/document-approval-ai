import { expect, test } from "@playwright/test"

test("The language changes, stays after a reload, and no key is missing", async ({
  page,
}) => {
  const heading = (name: string) => page.getByRole("heading", { name })

  await page.goto("/settings")
  await expect(heading("Configurações")).toBeVisible()

  await page.getByTestId("language-button").click()
  await page.getByRole("menuitemradio", { name: "English" }).click()
  await expect(heading("Settings")).toBeVisible()

  await page.reload()
  await expect(heading("Settings")).toBeVisible()
  await expect(page.locator("html")).toHaveAttribute("lang", "en")

  // A missing key is shown between these brackets, in the text or an attribute
  for (const [path, name] of [
    ["/settings", "Settings"],
    ["/admin", "Users"],
    ["/parts", "Parts"],
  ]) {
    await page.goto(path)
    await expect(heading(name)).toBeVisible()
    // The table arrives after the heading: wait for a user in it
    if (path === "/admin") {
      await expect(page.getByRole("cell", { name: /@/ }).first()).toBeVisible()
    }
    expect(await page.content()).not.toContain("⟦")
  }
})
