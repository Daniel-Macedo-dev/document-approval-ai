import { expect, test } from "@playwright/test"

import { shots } from "./shots.pages"

// Captures, not browser tests: there is nothing here unless SHOTS is set, which
// `bash scripts/check.sh shots [page]` does
const only = process.env.SHOTS
const wanted = shots.filter(([name]) => only === "all" || only === name)

for (const [name, state, role, go] of wanted) {
  test.describe(`${name} ${state}`, () => {
    if (role === "guest") {
      test.use({ storageState: { cookies: [], origins: [] } })
    }
    for (const width of [390, 1440]) {
      for (const theme of ["light", "dark"]) {
        test(`${width} ${theme}`, async ({ page }) => {
          await page.setViewportSize({ width, height: width < 500 ? 844 : 900 })
          await page.addInitScript((value) => {
            localStorage.setItem("vite-ui-theme", value)
          }, theme)
          await go(page)
          await page.screenshot({
            path: `../shots/${name}-${state}-${width}-${theme}.png`,
            // A dialog covers the window, not the page behind it. A full page
            // capture resizes the window, which mounts a failed paper again. A
            // state named "-window" shows what stands in view while it scrolls
            fullPage:
              state !== "paper-failed" &&
              !state.endsWith("-window") &&
              (await page.getByRole("dialog").count()) === 0,
            animations: "disabled",
          })
          const overflow = await page.evaluate(
            () => document.documentElement.scrollWidth - window.innerWidth,
          )
          expect(overflow, "horizontal scroll").toBeLessThanOrEqual(0)
        })
      }
    }
  })
}
