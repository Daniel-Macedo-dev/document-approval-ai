// The page of document-viewer.spec.ts. It is not part of the application.
import { StrictMode, useState } from "react"
import { createRoot } from "react-dom/client"

import {
  DocumentViewer,
  type Place,
} from "../../src/features/document/DocumentViewer"

declare global {
  interface Window {
    showPlace: (place: Place | null) => void
    openDocument: (src: string, place: Place) => void
  }
}

function Harness() {
  const [shown, show] = useState<{ src: string; place: Place | null }>({
    src: "/NF-03.pdf",
    place: null,
  })
  window.showPlace = (place) => show(({ src }) => ({ src, place }))
  window.openDocument = (src, place) => show({ src, place })

  return (
    <div style={{ position: "fixed", inset: 0 }}>
      <DocumentViewer {...shown} />
    </div>
  )
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Harness />
  </StrictMode>,
)
