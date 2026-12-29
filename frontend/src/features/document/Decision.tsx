import {
  useIsFetching,
  useIsMutating,
  useMutation,
  useQueryClient,
} from "@tanstack/react-query"
import type { AxiosError } from "axios"
import { Check, CircleAlert, Loader2 } from "lucide-react"
import { type MouseEvent, useEffect, useRef, useState } from "react"
import { useTranslation } from "react-i18next"

import { type Case, CasesService, type Refusal } from "@/client"
import { Money } from "@/components/Common/Money"
import { Button } from "@/components/ui/button"
import { useWords } from "@/i18n/words"

// Past these, a new fingerprint is the approval going on, not data to check
const APPROVED = ["approved", "posting", "posted"]

// Whether the values on the screen are no longer the ones the person had,
// whatever brought them. The last fingerprint of each case stays while the login
// does: a new login empties the cache
function useSeenChange(data: Case) {
  const queryClient = useQueryClient()
  const key = ["seen", data.id]
  const [last, setLast] = useState(
    () => queryClient.getQueryData<string>(key) ?? data.seen_fingerprint,
  )
  const [changed, setChanged] = useState(false)
  if (data.seen_fingerprint !== last) {
    setChanged(true)
    setLast(data.seen_fingerprint)
  }
  useEffect(() => {
    queryClient.setQueryDefaults(["seen"], { gcTime: Number.POSITIVE_INFINITY })
    queryClient.setQueryData(["seen", data.id], last)
  }, [queryClient, data.id, last])
  return {
    changed: changed && !APPROVED.includes(data.status),
    forget: () => setChanged(false),
  }
}

/** What the person may do with the case, and what became of it. */
export function Decision({
  data,
  loadedAt,
  fresh,
}: {
  data: Case
  /** When the case on screen arrived. */
  loadedAt: number
  /** Whether it arrived after the page was opened. */
  fresh: boolean
}) {
  const { t, i18n } = useTranslation("document")
  const words = useWords()
  const queryClient = useQueryClient()
  const queryKey = ["cases", data.id]
  const mutationKey = ["decisions", data.id]
  // The case on screen when an approval did not go through: the button waits
  // for one that arrived later
  const [before, setBefore] = useState<number>()
  // Set when a decision ends and by "try again": the focus moves once, when what
  // followed is on the screen, and no later load moves it
  const focusDue = useRef(false)
  const { mutate, isPending, isSuccess, isError, error } = useMutation({
    mutationKey,
    mutationFn: async (seen_fingerprint: string) =>
      (
        await CasesService.decideCase({
          path: { id: data.id },
          body: { action: "approve", seen_fingerprint },
          timeout: 30_000,
        })
      ).data,
    // Sent now or failed now: never kept for later, never sent again by itself
    networkMode: "always",
    retry: false,
    // In both, a load on its way is dropped: it may hold the case as it was
    onSuccess: async (answer) => {
      await queryClient.cancelQueries({ queryKey })
      queryClient.setQueryData(queryKey, answer)
    },
    onError: async () => {
      await queryClient.cancelQueries({ queryKey })
      setBefore(queryClient.getQueryState(queryKey)?.dataUpdatedAt)
    },
    // This case, the queue and any other that shows it are loaded again
    onSettled: () => {
      focusDue.current = true
      queryClient.invalidateQueries({ queryKey: ["cases"] })
    },
  })
  const sending = useIsMutating({ mutationKey }) > 0
  // Read from the cache at render: the page's own query can be a render behind
  const loading = useIsFetching({ queryKey }) > 0
  const { changed, forget } = useSeenChange(data)
  const approvable = data.allowed_actions.includes("approve")
  // The values on screen are not the ones to approve: they are from before this
  // page was opened, or from before an approval that did not go through
  const unread = (approvable && !fresh) || (isError && loadedAt === before)
  const offered = approvable && !unread

  // The button that was pressed may be gone, or gone and back: the focus goes to
  // what happened, never to the button
  const note = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!focusDue.current || isPending || loading) return
    // Success can be rendered before its case: the button has yet to go
    if (isSuccess && approvable) return
    focusDue.current = false
    if (document.activeElement === document.body) note.current?.focus()
  }, [isPending, loading, isSuccess, approvable])

  const approve = (event: MouseEvent) => {
    // Not the second click of a double click: the button may have gone and come
    // back under the pointer, with other values. A key's click counts 0
    if (event.detail > 1) return
    // Asked of the cache: a second press can come before the screen changes
    if (queryClient.isMutating({ mutationKey })) return
    forget()
    mutate(data.seen_fingerprint)
  }

  const code = (error as AxiosError<Refusal> | null)?.response?.data?.code
  const refusal =
    code && i18n.exists(`codes:refusal.${code}`)
      ? t(`codes:refusal.${code}`)
      : undefined
  // The refusal of changed data already says it
  const differs = changed && code !== "data_changed"
  const told = isSuccess || isError || differs || unread

  if (!offered && !told) return null

  return (
    <section
      aria-label={t("decision.label")}
      // The padding keeps what takes the focus or is selected from under the
      // bar. Not for the bar's own parts: it would scroll the page to "free" them
      className="sticky bottom-0 z-10 flex flex-col gap-3 border-t bg-background py-3 [html:has(&:not(:focus-within))]:scroll-pb-52"
    >
      {told && (
        <div
          ref={note}
          tabIndex={-1}
          role={isError || differs ? "alert" : "status"}
          className="flex gap-2 rounded-sm text-sm font-medium"
        >
          {isSuccess ? (
            <Check aria-hidden className="mt-0.5 size-4 shrink-0" />
          ) : (
            <CircleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
          )}
          <div>
            {isSuccess && <p>{t("decision.approved")}</p>}
            {isError && <p>{refusal ?? t("decision.noAnswer")}</p>}
            {differs && <p>{t("codes:refusal.data_changed")}</p>}
            {unread && (
              <p>{loading ? t("decision.loading") : t("decision.unread")}</p>
            )}
            {/* The status in the header may be out of view */}
            {isError && !unread && !refusal && (
              <p>
                {t("decision.current", { status: words.status[data.status] })}
              </p>
            )}
          </div>
        </div>
      )}
      {unread && !loading && (
        <Button
          variant="outline"
          className="h-11 self-start"
          onClick={() => {
            focusDue.current = true
            queryClient.refetchQueries({ queryKey })
          }}
        >
          {t("problem.retry")}
        </Button>
      )}
      {offered && (
        <div className="flex items-center justify-between gap-3">
          <div className="min-w-0 [overflow-wrap:anywhere]">
            <p className="text-sm">
              {data.supplier_name ?? t("common:notInformed")}
            </p>
            {/* Only an invoice has a total */}
            {data.document.type === "invoice" && (
              <p className="flex items-baseline gap-2">
                <span className="text-sm text-muted-foreground">
                  {t("total")}
                </span>
                <span className="text-base font-semibold">
                  <Money value={data.total} />
                </span>
              </p>
            )}
          </div>
          <Button
            // Not "disabled", which would drop the focus
            aria-disabled={sending}
            className="h-11 min-w-36 aria-disabled:cursor-wait"
            onClick={approve}
          >
            {sending ? (
              <Loader2 aria-hidden className="animate-spin" />
            ) : (
              <Check aria-hidden />
            )}
            {sending ? t("decision.approving") : words.action.approve}
          </Button>
        </div>
      )}
    </section>
  )
}
