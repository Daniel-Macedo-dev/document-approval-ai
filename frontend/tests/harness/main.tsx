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
  }
}

function Harness() {
  const [place, setPlace] = useState<Place | null>(null)
  window.showPlace = setPlace

  return (
    <div style={{ position: "fixed", inset: 0 }}>
      <DocumentViewer src="/NF-03.pdf" place={place} />
    </div>
  )
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Harness />
  </StrictMode>,
)
