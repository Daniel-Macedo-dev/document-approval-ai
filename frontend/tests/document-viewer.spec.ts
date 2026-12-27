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
import { expect, type Page, test } from "@playwright/test"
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
  copyFileSync(path.join(fixtures, "NF-03.pdf"), path.join(outDir, "NF-03.pdf"))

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
      return hit === mark
    })

/** Every edge of every mark is at most 2 px from its box on the drawn page. */
const expectMarked = (page: Page, place: Place, level: number) =>
  expect(async () => {
    await expect(marks(page)).toHaveCount(place.boxes.length)
    const drawn = await pageBox(page, place.page)
    expect(Math.abs(drawn.width - (PAGE_WIDTH * level * 96) / 72)).toBeLessThan(
      2,
    )
    const scale = drawn.width / PAGE_WIDTH

    for (const [i, [left, bottom, right, top]] of place.boxes.entries()) {
      const mark = (await marks(page).nth(i).boundingBox())!
      const off = [
        mark.x - (drawn.x + left * scale),
        mark.y - (drawn.y + (PAGE_HEIGHT - top) * scale),
        mark.x + mark.width - (drawn.x + right * scale),
        mark.y + mark.height - (drawn.y + (PAGE_HEIGHT - bottom) * scale),
      ]
      expect(Math.max(...off.map(Math.abs))).toBeLessThanOrEqual(2)
    }
  }).toPass({ timeout: 10_000 })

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

  // The viewer's own controls stay on top of a mark scrolled under them
  const low: Place = { page: 1, boxes: [[270, 100, 325, 120]] }
  await show(page, low)
  await expect(marks(page)).toBeInViewport({ ratio: 1 })
  const control = (await page
    .locator("embedpdf-viewer [data-float]")
    .filter({ hasText: "2" })
    .boundingBox())!
  const controlMiddle = control.y + control.height / 2
  const shown = (await marks(page).boundingBox())!
  await page.mouse.wheel(0, shown.y + shown.height / 2 - controlMiddle)
  await expect
    .poll(async () => {
      const box = (await marks(page).boundingBox())!
      return Math.abs(box.y + box.height / 2 - controlMiddle)
    })
    .toBeLessThan(5)
  expect(await isOnTop(page)).toBe(false)

  await page.setViewportSize({ width: 900, height: 600 })
  await expectMarked(page, low, 1)

  await show(page, null)
  await expect(marks(page)).toHaveCount(0)
  check()
})
