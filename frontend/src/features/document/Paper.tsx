import { useQuery } from "@tanstack/react-query"
import { lazy, Suspense, useEffect, useState } from "react"
import { ErrorBoundary } from "react-error-boundary"
import { useTranslation } from "react-i18next"

import { DocumentsService } from "@/client"
import { useTheme } from "@/components/theme-provider"
import { Button } from "@/components/ui/button"
import { cn } from "@/lib/utils"
import type { Selection } from "./selection"

// Heavy (scripts and wasm): loaded only when a paper is shown
const DocumentViewer = lazy(async () => ({
  default: (await import("./DocumentViewer")).DocumentViewer,
}))

/** The document itself, with the selected value marked on it. */
export function Paper({
  documentId,
  selection,
  className,
}: {
  documentId: string
  selection?: Selection
  /** The size of the paper, the same in every state. */
  className: string
}) {
  const { t, i18n } = useTranslation("document")
  const { resolvedTheme } = useTheme()
  const { data, isError, isFetching, refetch } = useQuery({
    queryKey: ["documents", documentId, "file"],
    queryFn: async () => {
      const path = { id: documentId }
      return (await DocumentsService.readDocumentFile({ path })).data as Blob
    },
    // The file of a document never changes
    staleTime: Number.POSITIVE_INFINITY,
    retry: 1,
  })
  const [file, setFile] = useState<{ blob: Blob; url: string }>()
  // The file the viewer could not open: the next one is tried afresh
  const [broken, setBroken] = useState<Blob>()

  // The viewer cannot send the token, so it is given the file we fetched
  useEffect(() => {
    if (!data) return
    const url = URL.createObjectURL(data)
    setFile({ blob: data, url })
    return () => URL.revokeObjectURL(url)
  }, [data])
  // Never the address of the file before this one, which is revoked
  const src = file && file.blob === data ? file.url : undefined

  const loading = (
    <p role="status" className="p-4">
      {t("loading")}
    </p>
  )
  const failed = (action: string, onClick: () => void) => (
    <div
      role="alert"
      className="flex flex-col items-center gap-3 p-4 text-foreground"
    >
      <p>{t("paper.failed")}</p>
      <Button variant="outline" onClick={onClick}>
        {action}
      </Button>
    </div>
  )

  return (
    <>
      {selection && !selection.place && (
        <p role="status" className="text-sm font-semibold">
          {t("paper.noPlace")}
        </p>
      )}
      <div
        className={cn(
          "relative overflow-hidden rounded-md border bg-muted/40 text-center text-sm text-muted-foreground",
          className,
        )}
      >
        <div className="absolute inset-0 flex flex-col items-center justify-center">
          {isFetching ? (
            loading
          ) : (data && broken === data) || (isError && !data) ? (
            failed(t("problem.retry"), () => refetch())
          ) : src ? (
            // The viewer's script may not download. lazy() keeps that failure,
            // so only loading the page again can try it once more
            <ErrorBoundary
              fallback={failed(t("paper.reload"), () =>
                window.location.reload(),
              )}
            >
              <Suspense fallback={loading}>
                <div className="size-full text-left">
                  <DocumentViewer
                    src={src}
                    place={selection?.place ?? null}
                    theme={resolvedTheme}
                    locale={i18n.language}
                    onFail={() => setBroken(data)}
                  />
                </div>
              </Suspense>
            </ErrorBoundary>
          ) : (
            loading
          )}
        </div>
      </div>
    </>
  )
}
