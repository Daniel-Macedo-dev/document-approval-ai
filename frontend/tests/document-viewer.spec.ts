import {
  copyFileSync,
  mkdirSync,
  mkdtempSync,
  readdirSync,
  readFileSync,
  rmSync,
  statSync,
} from "node:fs"
import { createServer } from "node:net"
import { tmpdir } from "node:os"
import path from "node:path"
import { fileURLToPath } from "node:url"
import { gzipSync } from "node:zlib"
import { expect, type Locator, type Page, test } from "@playwright/test"
import react from "@vitejs/plugin-react-swc"
import { build, type PreviewServer, preview } from "vite"

// What the viewer needs from the Content-Security-Policy to show a document:
// - script-src 'self' 'wasm-unsafe-eval': its scripts, and compiling the PDF
//   engine (WebAssembly). Without the second, no page is drawn;
// - worker-src 'self': the engine and image encoder workers are our own files;
// - connect-src 'self': the PDF and the wasm are fetched from our origin;
// - img-src blob:: the pages are shown as blob images.
// It needs no 'unsafe-inline' for styles, no data: and no other origin. The
// workers get the same policy, from the headers of their own files. An
// application adds its own sources to these.
const CSP = [
  "default-src 'none'",
  "script-src 'self' 'wasm-unsafe-eval'",
  "worker-src 'self'",
  "connect-src 'self'",
  "img-src blob:",
].join("; ")

// The fixture is A4
const PAGE_WIDTH = 595.276
const PAGE_HEIGHT = 841.89

type Box = [number, number, number, number]
type Place = { page: number; boxes: Box[] }

const here = fileURLToPath(new URL(".", import.meta.url))
const fixtures = path.join(here, "fixtures")
const places: (Place & { id: string })[] = JSON.parse(
  readFileSync(path.join(fixtures, "NF-03.places.json"), "utf8"),
)
const captures = process.env.CAPTURE_DIR ?? "test-results/captures"

let outDir: string
let server: PreviewServer
let origin: string

test.use({ storageState: { cookies: [], origins: [] } })
// One worker, so the harness is built once
test.describe.configure({ mode: "default" })

const freePort = () =>
  new Promise<number>((resolve) => {
    const probe = createServer().listen(0, "127.0.0.1", () => {
      const { port } = probe.address() as { port: number }
      probe.close(() => resolve(port))
    })
  })

const files = (dir: string): string[] =>
  readdirSync(dir).flatMap((name) => {
    const file = path.join(dir, name)
    return statSync(file).isDirectory() ? files(file) : [file]
  })

const printSize = (title: string, list: string[]) => {
  const rows: Record<string, { files: number; raw: number; gzip: number }> = {}
  for (const file of list) {
    const extension = path.extname(file).slice(1)
    const kind = ["js", "css", "wasm"].includes(extension) ? extension : "other"
    const data = readFileSync(file)
    rows[kind] ??= { files: 0, raw: 0, gzip: 0 }
    rows[kind].files += 1
    rows[kind].raw += data.length
    rows[kind].gzip += gzipSync(data).length
  }
  console.log(`${title} (bytes, React included): ${JSON.stringify(rows)}`)
}

test.beforeAll(async () => {
  test.setTimeout(180_000)
  outDir = mkdtempSync(path.join(tmpdir(), "viewer-harness-"))
  const config = {
    configFile: false as const,
    root: path.join(here, "harness"),
    logLevel: "warn" as const,
    plugins: [react()],
    build: { outDir, emptyOutDir: true },
  }
  await build(config)
  printSize("Harness build, all files", files(outDir))
  for (const name of ["NF-03.pdf", "paper-000812.pdf"]) {
    copyFileSync(path.join(fixtures, name), path.join(outDir, name))
  }

  const port = await freePort()
  server = await preview({
    ...config,
    preview: {
      host: "127.0.0.1",
      port,
      strictPort: true,
      headers: { "Content-Security-Policy": CSP },
    },
  })
  origin = `http://127.0.0.1:${port}`
  mkdirSync(captures, { recursive: true })
})

test.afterAll(async () => {
  await server?.close()
  rmSync(outDir, { recursive: true, force: true })
})

/** Opens the harness and records everything that must not happen. */
const open = async (page: Page) => {
  const requests: string[] = []
  const problems: string[] = []
  // The context also sees the requests of the workers
  page.context().on("request", (request) => requests.push(request.url()))
  page.on("pageerror", (error) => problems.push(error.message))
  page.on("console", (message) => {
    const text = message.text()
    if (message.type() === "error" || /Content.Security.Policy/i.test(text)) {
      problems.push(text)
    }
  })
  await page.exposeFunction("reportViolation", (text: string) =>
    problems.push(`CSP violation: ${text}`),
  )
  await page.addInitScript(() => {
    document.addEventListener("securitypolicyviolation", (event) => {
      ;(window as any).reportViolation(
        `${event.violatedDirective} ${event.blockedURI}`,
      )
    })
  })
  await page.goto(origin)
  await expect(
    drawnPages(page).first().locator("img, canvas").first(),
  ).toBeAttached({ timeout: 30_000 })

  const check = () => {
    const outside = requests.filter(
      (url) => !url.startsWith("data:") && new URL(url).origin !== origin,
    )
    expect(outside).toEqual([])
    expect(problems).toEqual([])
    // The wasm is asked for by a worker: proof that those are recorded too
    expect(requests.some((url) => url.endsWith(".wasm"))).toBe(true)
  }
  return { requests, check }
}

const drawnPages = (page: Page) =>
  page.locator('embedpdf-viewer [style*="isolation: isolate"]')

const marks = (page: Page) => page.getByTestId("place-mark")

const show = (page: Page, place: Place | null) =>
  page.evaluate((value) => window.showPlace(value), place)

const zoomTo = (page: Page, level: number) =>
  page.evaluate((value) => {
    const element = document.querySelector("embedpdf-viewer") as any
    element.viewer.get("stage").zoomTo(value)
  }, level)

/** The drawn element of a page, chosen by where the stage says the page is. */
const pageBox = async (page: Page, number: number) => {
  const expected = await page.evaluate((index) => {
    const element = document.querySelector("embedpdf-viewer") as any
    const pages = element.shadowRoot.querySelector(
      '[style*="--epdf-canvas"]',
    ) as HTMLElement
    const at = element.viewer.get("stage").getPageBox(index)
    const origin = pages.getBoundingClientRect()
    return { x: origin.x + at.screenX, y: origin.y + at.screenY }
  }, number - 1)

  for (const drawn of await drawnPages(page).all()) {
    const box = await drawn.boundingBox()
    if (box && Math.hypot(box.x - expected.x, box.y - expected.y) < 10) {
      return box
    }
  }
  throw new Error(`page ${number} is not drawn`)
}

/** Whether the first mark is what is painted at its centre. */
const isOnTop = (page: Page) =>
  marks(page)
    .first()
    .evaluate((mark: HTMLElement) => {
      const root = mark.getRootNode() as ShadowRoot
      const box = mark.getBoundingClientRect()
      mark.style.pointerEvents = "auto"
      const hit = root.elementFromPoint(
        box.x + box.width / 2,
        box.y + box.height / 2,
      )
      mark.style.pointerEvents = "none"
      // The mark, or its tint inside it
      return mark.contains(hit)
    })

// The mark has this much air around its box, in px
const AIR = 1 // at the sides
const GAP = 1 // above and below

/** Every edge of every mark, less its air, is at most 2 px from its box. */
const expectMarked = (page: Page, place: Place, level: number) =>
  expect(async () => {
    await expect(marks(page)).toHaveCount(place.boxes.length)
    const drawn = await pageBox(page, place.page)
    expect(Math.abs(drawn.width - (PAGE_WIDTH * level * 96) / 72)).toBeLessThan(
      2,
    )
    const across = drawn.width / PAGE_WIDTH
    const down = drawn.height / PAGE_HEIGHT

    for (const [i, [left, bottom, right, top]] of place.boxes.entries()) {
      const mark = (await marks(page).nth(i).boundingBox())!
      const off = [
        mark.x + AIR - (drawn.x + left * across),
        mark.y + GAP - (drawn.y + (PAGE_HEIGHT - top) * down),
        mark.x + mark.width - AIR - (drawn.x + right * across),
        mark.y + mark.height - GAP - (drawn.y + (PAGE_HEIGHT - bottom) * down),
      ]
      expect(Math.max(...off.map(Math.abs))).toBeLessThanOrEqual(2)
      await expectVisibleStyle(marks(page).nth(i))
    }
  }).toPass({ timeout: 10_000 })

/**
 * The mark can be seen: a solid outline in its own colour, on dark paper too, a
 * tint that is mixed with the page, and no transparency.
 */
const expectVisibleStyle = async (mark: Locator) => {
  const style = await mark.evaluate((element) => {
    const computed = getComputedStyle(element)
    const tint = getComputedStyle(element.firstElementChild!)
    return {
      outlineStyle: computed.outlineStyle,
      outlineWidth: computed.outlineWidth,
      outlineColor: computed.outlineColor,
      outlineBlend: computed.mixBlendMode,
      background: tint.backgroundColor,
      tintBlend: tint.mixBlendMode,
      opacity: computed.opacity,
      visibility: computed.visibility,
    }
  })
  // A computed colour with no alpha is written rgb(); with alpha, rgba()
  const alpha = (colour: string) =>
    colour.startsWith("rgba") ? Number(colour.split(",")[3].slice(0, -1)) : 1
  expect(style.outlineStyle).toBe("solid")
  expect(Number.parseFloat(style.outlineWidth)).toBeGreaterThan(0)
  expect(alpha(style.outlineColor)).toBe(1)
  expect(alpha(style.background)).toBeGreaterThan(0)
  expect(style.outlineBlend).toBe("normal")
  expect(style.tintBlend).toBe("multiply")
  expect(style.opacity).toBe("1")
  expect(style.visibility).toBe("visible")
}

test("marks each value at its place, at 100% and 175%", async ({ page }) => {
  test.slow() // six captures
  const { requests, check } = await open(page)

  for (const level of [1, 1.75]) {
    await zoomTo(page, level)
    for (const place of places) {
      await show(page, { page: place.page, boxes: place.boxes })
      await expectMarked(page, place, level)
      await expect(marks(page).first()).toBeInViewport({ ratio: 1 })
      await expect.poll(() => isOnTop(page)).toBe(true)
      // The page image at the new zoom arrives after the layout
      await page.waitForTimeout(700)
      await page.screenshot({
        path: path.join(captures, `${place.id}-${level * 100}.png`),
      })
    }
  }

  check()
  const loaded = files(outDir).filter(
    (file) =>
      !file.endsWith(".pdf") &&
      requests.some((url) => url.endsWith(`/${path.basename(file)}`)),
  )
  printSize("Downloaded to show the document", loaded)
})

test("the mark follows another place, zoom, scroll and resize", async ({
  page,
}) => {
  const { check } = await open(page)
  const [first, second, third] = places
  await zoomTo(page, 1)

  await show(page, first)
  await expectMarked(page, first, 1)

  // Another place moves the mark
  await show(page, second)
  await expectMarked(page, second, 1)
  await expect(marks(page)).toBeInViewport({ ratio: 1 })

  // A page that does not exist: no mark, and the document stays
  await show(page, { page: 9, boxes: second.boxes })
  await expect(marks(page)).toHaveCount(0)
  await expect(drawnPages(page).first()).toBeVisible()

  const twoBoxes: Place = { page: 1, boxes: [first.boxes[0], third.boxes[0]] }
  await show(page, twoBoxes)
  await expectMarked(page, twoBoxes, 1)

  // Zoom alone, without asking for the place again
  await zoomTo(page, 1.75)
  await expectMarked(page, twoBoxes, 1.75)
  await zoomTo(page, 1)

  await show(page, third)
  await expectMarked(page, third, 1)
  const before = (await marks(page).boundingBox())!
  await page.mouse.move(640, 400)
  await page.mouse.wheel(0, 120)
  await expect
    .poll(async () => (await marks(page).boundingBox())!.y)
    .toBeLessThan(before.y - 50)
  await expectMarked(page, third, 1)

  // No control of the viewer floats over the paper, where it would hide a mark
  const low: Place = { page: 1, boxes: [[270, 100, 325, 120]] }
  await show(page, low)
  await expectMarked(page, low, 1)
  await expect(marks(page)).toBeInViewport({ ratio: 1 })
  await expect(page.locator("embedpdf-viewer [data-float]")).toHaveCount(0)

  await page.setViewportSize({ width: 900, height: 600 })
  await expectMarked(page, low, 1)

  await show(page, null)
  await expect(marks(page)).toHaveCount(0)
  check()
})

test("marks a place also with the viewer's controls removed", async ({
  page,
}) => {
  const { check } = await open(page)
  await zoomTo(page, 1)
  await page.evaluate(() => {
    const root = document.querySelector("embedpdf-viewer")!.shadowRoot!
    root.querySelector('[style*="--epdf-canvas"] > .contents')?.remove()
  })

  await show(page, places[0])
  await expectMarked(page, places[0], 1)
  check()
})

test("another document: the mark is drawn on the new one only", async ({
  page,
}) => {
  const { check } = await open(page)
  await show(page, places[0])
  await expect(marks(page).first()).toBeVisible()

  let release = () => {}
  const held = new Promise<void>((resolve) => {
    release = resolve
  })
  await page.context().route("**/paper-000812.pdf", async (route) => {
    await held
    await route.continue()
  })
  // The total of that invoice
  const total: Place = { page: 1, boxes: [[497.32, 534.32, 543.09, 544.66]] }
  await page.evaluate(
    (place) => window.openDocument("/paper-000812.pdf", place),
    total,
  )
  // While the new document is on its way, no mark
  await expect(marks(page)).toHaveCount(0)
  await page.waitForTimeout(500)
  await expect(marks(page)).toHaveCount(0)

  release()
  await expect(marks(page)).toHaveCount(1, { timeout: 30_000 })
  await zoomTo(page, 1)
  await expectMarked(page, total, 1)
  check()
})

// A value broken over two lines: the end of one and the start of the next
const overTwoLines: Place = {
  page: 1,
  boxes: [
    [300, 410, 560, 420],
    [40, 398, 120, 408],
  ],
}

for (const [width, height, level] of [
  [720, 720, 1],
  [1280, 720, 1.75],
]) {
  test(`shows all of a value over two lines: ${width}x${height} at ${level * 100}%`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height })
    const { check } = await open(page)
    await zoomTo(page, level)

    await show(page, overTwoLines)
    await expectMarked(page, overTwoLines, level)
    for (const i of [0, 1]) {
      await expect(marks(page).nth(i)).toBeInViewport({ ratio: 1 })
    }
    check()
  })
}

test("keeps the first box in view when the whole value does not fit", async ({
  page,
}) => {
  await page.setViewportSize({ width: 720, height: 720 })
  const { check } = await open(page)
  await zoomTo(page, 1.75)

  await show(page, overTwoLines)
  await expectMarked(page, overTwoLines, 1.75) // and the zoom is as it was
  await expect(marks(page).first()).toBeInViewport({ ratio: 1 })
  await expect(marks(page).nth(1)).not.toBeInViewport({ ratio: 1 })
  check()
})

// Below the page, and to the right of it
const outsidePage: Box[] = [
  [100, -60, 160, -50],
  [610, 510, 640, 520],
]

for (const box of outsidePage) {
  test(`draws and scrolls nothing for a box outside the page: ${box}`, async ({
    page,
  }) => {
    const { check } = await open(page)
    await zoomTo(page, 1)
    // Away from where a document opens, so that any scroll shows
    await page.mouse.move(640, 400)
    await page.mouse.wheel(0, 200)
    await expect.poll(async () => (await pageBox(page, 1)).y).toBeLessThan(-100)
    await page.waitForTimeout(500)
    const before = await pageBox(page, 1)

    await show(page, { page: 1, boxes: [box] })
    await page.waitForTimeout(500) // time for a scroll, had one been asked
    await expect(marks(page)).toHaveCount(0)
    expect(await pageBox(page, 1)).toEqual(before)
    check()
  })
}

test("marks only the box that is on the page", async ({ page }) => {
  const { check } = await open(page)
  await zoomTo(page, 1)
  const onPage: Place = { page: 1, boxes: [places[2].boxes[0]] }

  await show(page, { page: 1, boxes: [outsidePage[1], onPage.boxes[0]] })
  await expectMarked(page, onPage, 1)
  await expect(marks(page)).toBeInViewport({ ratio: 1 })
  check()
})

test("cuts a box that is partly on the page", async ({ page }) => {
  const { check } = await open(page)
  await zoomTo(page, 1)

  // Over the right edge, then over the bottom left corner
  for (const [box, cut] of [
    [
      [560, 500, 640, 520],
      [560, 500, PAGE_WIDTH, 520],
    ],
    [
      [-30, -20, 60, 30],
      [0, 0, 60, 30],
    ],
  ] satisfies [Box, Box][]) {
    await show(page, { page: 1, boxes: [box] })
    await expectMarked(page, { page: 1, boxes: [cut] }, 1)
  }
  check()
})
