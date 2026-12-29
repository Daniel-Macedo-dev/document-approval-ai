import {
  type EmbedPdfViewerElement,
  PDFViewer,
  type Viewer,
} from "@embedpdf/viewer-react"
import { useEffect, useRef, useState } from "react"

/** Where a value is written, as the server sends it. */
export type Place = {
  /** The first page is 1. */
  page: number
  /** [left, bottom, right, top] in PDF points, from the bottom left of the page. */
  boxes: readonly (readonly [number, number, number, number])[]
}

type Props = {
  /** The address of the PDF, on our own server. */
  src: string
  /** A new object brings the mark into view again. */
  place: Place | null
}

export function DocumentViewer({ src, place }: Props) {
  const element = useRef<EmbedPdfViewerElement>(null)
  const [viewer, setViewer] = useState<Viewer | null>(null)

  useEffect(() => {
    if (viewer && place && element.current) {
      return markPlace(viewer, element.current, place)
    }
  }, [viewer, place])

  return (
    <PDFViewer
      src={src}
      elementRef={element}
      onReady={setViewer}
      readOnly
      features={{ "documents.open": false }}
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
  place: Place,
) {
  const index = place.page - 1
  let marks: HTMLElement[] = []
  let shownIn: string | null = null
  let frame = 0

  // Above the pages and below the floating controls, which the viewer draws
  // after them. It adds pages while it scrolls, so the marks are moved again.
  const stack = (surface: Node) => {
    const controls = (surface as Element).querySelector(":scope > .contents")
    if (marks[marks.length - 1]?.nextSibling !== controls) {
      for (const mark of marks) surface.insertBefore(mark, controls)
    }
  }
  const observer = new MutationObserver(([change]) => stack(change.target))

  const clear = () => {
    observer.disconnect()
    for (const mark of marks) mark.remove()
    marks = []
  }

  const read = () => {
    const stage = viewer.get("stage")
    const page = viewer.documents.listPages()[index]
    const surface = element.shadowRoot?.querySelector<HTMLElement>(PAGES)
    if (!page || !surface || !stage.getViewportSize().width) return null

    const rects = onVisiblePage(place.boxes, page.pdfCropBox)
    const drawn = rects.map((rect) => stage.pageRectToViewport(index, rect))
    const id = viewer.documents.getActiveId()
    return { stage, surface, id, rects, drawn }
  }

  const stop = viewer.watch(
    read,
    (now) => {
      clear()
      if (!now) return

      marks = now.drawn.flatMap((rect) => (rect ? [createMark(rect)] : []))
      stack(now.surface)
      observer.observe(now.surface, { childList: true })

      if (shownIn === now.id || !now.rects.length) return
      shownIn = now.id
      // In the next frame: the viewer places a new document first
      frame = requestAnimationFrame(() => {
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

// Inline styles: the application's CSS does not reach inside the viewer. The
// outline is outside the box, and the tint only darkens, so the text stays.
function createMark(rect: Rect) {
  const mark = document.createElement("div")
  mark.dataset.testid = "place-mark"
  Object.assign(mark.style, {
    position: "absolute",
    left: `${rect.x}px`,
    top: `${rect.y}px`,
    width: `${rect.width}px`,
    height: `${rect.height}px`,
    pointerEvents: "none",
    outline: "2px solid #c2410c",
    background: "rgb(250 204 21 / 0.3)",
    mixBlendMode: "multiply",
  })
  return mark
}
