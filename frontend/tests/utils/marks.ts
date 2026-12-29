import { expect, type Page } from "@playwright/test"

import type { Box } from "../answers/cases"

/** Each mark, its air of 1 px taken off, is at most 2 px from its box. */
export const expectMarks = (page: Page, boxes: Box[]) =>
  expect(async () => {
    const marks = page.getByTestId("place-mark")
    await expect(marks).toHaveCount(boxes.length, { timeout: 1000 })
    const drawn = (await page
      .locator('embedpdf-viewer [style*="isolation: isolate"]')
      .boundingBox({ timeout: 1000 }))!
    // The papers are A4, in points
    const across = drawn.width / 595.276
    const down = drawn.height / 841.89
    for (const [i, [left, bottom, right, top]] of boxes.entries()) {
      const mark = (await marks.nth(i).boundingBox())!
      const off = [
        mark.x + 1 - (drawn.x + left * across),
        mark.y + 1 - (drawn.y + (841.89 - top) * down),
        mark.x + mark.width - 1 - (drawn.x + right * across),
        mark.y + mark.height - 1 - (drawn.y + (841.89 - bottom) * down),
      ]
      expect(Math.max(...off.map(Math.abs))).toBeLessThanOrEqual(2)
    }
  }).toPass({ timeout: 30_000 })
