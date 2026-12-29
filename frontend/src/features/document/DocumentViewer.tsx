import {
  type EmbedPdfViewerElement,
  type LayoutFunction,
  PDFViewer,
  type Viewer,
} from "@embedpdf/viewer-react"
import { useEffect, useRef, useState } from "react"

/** Where a value is written, as the server sends it. */
export type Place = {
  /** The first page is 1. */
  page: number
  /** [left, bottom, right, top] in PDF points, from the bottom left of the page. */
  boxes: readonly (readonly number[])[]
}

type Props = {
  /** The address of the PDF, on our own server. */
  src: string
  /** A new object brings the mark into view again. */
  place: Place | null
  theme?: "light" | "dark"
  /** The language of the viewer's own words. */
  locale?: string
  /** The viewer could not open the file. */
  onFail?: () => void
}

// A reader of an invoice only needs to zoom. The other tools are left out, and
// with them the floating control of the pages, which covered the paper
const layout: LayoutFunction = (all) =>
  all.removeBar("pager").addBar("main", {
    place: "top",
    center: [
      {
        id: "zoom",
        items: [
          {
            custom: "zoom",
            command: "menu:zoom",
            variants: ["inline", "button"],
          },
        ],
      },
    ],
  })

const features = {
  annotations: false,
  attachments: false,
  comments: false,
  "documents.open": false,
  forms: false,
  outline: false,
  pages: false,
  search: false,
  shapes: false,
  signatures: false,
  stamps: false,
  thumbnails: false,
}

export function DocumentViewer({ src, place, theme, locale, onFail }: Props) {
  const element = useRef<EmbedPdfViewerElement>(null)
  const [viewer, setViewer] = useState<Viewer | null>(null)

  useEffect(() => {
    if (viewer && place && element.current) {
      return markPlace(viewer, element.current, src, place)
    }
  }, [viewer, src, place])

  useEffect(() => {
    if (!viewer || !onFail) return
    return viewer.watch(
      // Only of the file shown now. An opened document's id is its address,
      // but one that fails to open keeps a passing id ("pending:1") and is
      // only named after the end of its address
      () => {
        const active = viewer.documents.getActive()
        const shown = active?.id === src || src.endsWith(`/${active?.name}`)
        return shown ? active?.status : undefined
      },
      (status) => {
        if (status === "error") onFail()
      },
      { immediate: true },
    )
  }, [viewer, src, onFail])

  return (
    <PDFViewer
      src={src}
      theme={theme}
      locale={locale}
      layout={layout}
      elementRef={element}
      onReady={setViewer}
      readOnly
      features={features}
      style={{ height: "100%" }}
    />
  )
}

// The viewer has no public slot to draw on a page. The marks are added to the
// element that holds the pages, at the positions its stage API gives. Finding
// that element depends on the viewer's markup: check it when upgrading.
const PAGES = '[style*="--epdf-canvas"]'

/** Draws the place and keeps it on the page. Returns the function that removes it. */
function markPlace(
  viewer: Viewer,
  element: EmbedPdfViewerElement,
  src: string,
  place: Place,
) {
  const index = place.page - 1
  let marks: HTMLElement[] = []
  let shownIn: string | null = null
  let frame = 0

  // Above the pages and below the floating controls, which the viewer draws
  // after them. It adds pages while it scrolls, so the marks are moved again.
  const stack = (surface: Element) => {
    const controls = surface.querySelector(":scope > .contents")
    const last = marks[marks.length - 1]
    // Without controls, a new mark has the same "next" as a placed one: none
    if (last?.parentNode !== surface || last.nextSibling !== controls) {
      for (const mark of marks) surface.insertBefore(mark, controls)
    }
  }
  const observer = new MutationObserver(([change]) =>
    stack(change.target as Element),
  )

  const clear = () => {
    observer.disconnect()
    for (const mark of marks) mark.remove()
    marks = []
  }

  const read = () => {
    const id = viewer.documents.getActiveId()
    // Not on the document before this one. A document's id is its address
    if (id !== src) return null
    const stage = viewer.get("stage")
    const page = viewer.documents.listPages()[index]
    const surface = element.shadowRoot?.querySelector<HTMLElement>(PAGES)
    if (!page || !surface || !stage.getViewportSize().width) return null

    const rects = onVisiblePage(place.boxes, page.pdfCropBox)
    const drawn = rects.map((rect) => stage.pageRectToViewport(index, rect))
    return { stage, surface, id, rects, drawn }
  }

  const stop = viewer.watch(
    read,
    (now) => {
      clear()
      // A queued scroll is stale, and its document may be closed already: the
      // viewer changes documents before React removes this watch
      cancelAnimationFrame(frame)
      if (!now) return

      marks = now.drawn.flatMap((rect) => (rect ? [createMark(rect)] : []))
      stack(now.surface)
      observer.observe(now.surface, { childList: true })

      if (shownIn === now.id || !now.rects.length) return
      // In the next frame: the viewer places a new document first
      frame = requestAnimationFrame(() => {
        shownIn = now.id
        const reveal = (rect: Rect) =>
          now.stage.reveal(index, {
            rect,
            align: { x: "center", y: "center" },
            zoom: "keep",
            behavior: "instant",
          })
        const all = around(now.rects)
        reveal(all)
        // Measured after that: in every page layout the page is now laid out
        const size = now.stage.getViewportSize()
        const shown = now.stage.pageRectToViewport(index, all)
        if (shown && (shown.width > size.width || shown.height > size.height)) {
          reveal(now.rects[0])
        }
      })
    },
    {
      immediate: true,
      isEqual: (a, b) =>
        a?.surface === b?.surface &&
        a?.id === b?.id &&
        JSON.stringify(a?.drawn) === JSON.stringify(b?.drawn),
    },
  )

  return () => {
    stop()
    cancelAnimationFrame(frame)
    clear()
  }
}

/** A rectangle as the stage counts: points from the top left of the page. */
type Rect = { x: number; y: number; width: number; height: number }

/** The parts of the boxes that are on the visible page, the crop box. */
function onVisiblePage(
  boxes: Place["boxes"],
  crop: { left: number; bottom: number; right: number; top: number },
): Rect[] {
  return boxes.flatMap(([left, bottom, right, top]) => {
    const x = Math.max(left, crop.left)
    const y = Math.min(top, crop.top)
    const width = Math.min(right, crop.right) - x
    const height = y - Math.max(bottom, crop.bottom)
    if (width <= 0 || height <= 0) return []
    return [{ x: x - crop.left, y: crop.top - y, width, height }]
  })
}

/** The smallest rectangle that holds all of them. */
function around(rects: Rect[]): Rect {
  const x = Math.min(...rects.map((rect) => rect.x))
  const y = Math.min(...rects.map((rect) => rect.y))
  return {
    x,
    y,
    width: Math.max(...rects.map((rect) => rect.x + rect.width)) - x,
    height: Math.max(...rects.map((rect) => rect.y + rect.height)) - y,
  }
}

// The mark goes this far around the value, in px. Little, and no halo around the
// outline: on a phone the line above and the word before are only a few px away
const AIR = 1

// Inline styles: the application's CSS does not reach inside the viewer. The
// 2 px outline is half inside the air: it starts at the edge of the value and
// ends 2 px from it. It has its own colour, 3:1 or more on white paper and on a
// dark head, in grey too. Only the tint is mixed with the page: it only darkens,
// so it is light, and the light text of a dark head stays bright.
function createMark(rect: Rect) {
  const mark = document.createElement("div")
  mark.dataset.testid = "place-mark"
  Object.assign(mark.style, {
    position: "absolute",
    left: `${rect.x - AIR}px`,
    top: `${rect.y - AIR}px`,
    width: `${rect.width + 2 * AIR}px`,
    height: `${rect.height + 2 * AIR}px`,
    pointerEvents: "none",
    outline: "2px solid #f26411",
    outlineOffset: "-1px",
    borderRadius: "2px",
  })
  const tint = mark.appendChild(document.createElement("div"))
  Object.assign(tint.style, {
    height: "100%",
    background: "rgb(254 240 138 / 0.45)",
    mixBlendMode: "multiply",
  })
  return mark
}
