import { zodResolver } from "@hookform/resolvers/zod"
import {
  useIsFetching,
  useMutation,
  useMutationState,
  useQueryClient,
} from "@tanstack/react-query"
import type { AxiosError } from "axios"
import { Check, CircleAlert, Loader2 } from "lucide-react"
import { type MouseEvent, useEffect, useRef, useState } from "react"
import { useForm } from "react-hook-form"
import { useTranslation } from "react-i18next"
import { z } from "zod"

import {
  type Action,
  type Case,
  CasesService,
  type DecisionCreate,
  type Refusal,
} from "@/client"
import { Money } from "@/components/Common/Money"
import { Button } from "@/components/ui/button"
import { Dialog } from "@/components/ui/dialog"
import { reasonField } from "@/i18n/validation"
import { useWords } from "@/i18n/words"
import { ReasonDialog, type ReasonForm } from "./ReasonDialog"

// Past these, a new fingerprint is the decision going on, not data to check
const DECIDED = ["approved", "rejected", "sent_back", "posting", "posted"]

// As they stand in the bar: the filled one last, at the right
const ACTIONS = ["reject", "send_back", "pass_to_approver", "approve"] as const

const reasonForm = z.object({ reason: reasonField() })

// Whether the values on the screen are no longer the ones the person had,
// whatever brought them. The last fingerprint of each case stays while the login
// does: a new login empties the cache
function useSeenChange(data: Case, passedOn: boolean) {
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
  // Waiting for approval is not the end: it is held back only when this screen
  // has just passed the case on
  const moved =
    DECIDED.includes(data.status) ||
    (passedOn && data.status === "waiting_approval")
  return {
    changed: changed && !moved,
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
  // The case on screen when a decision did not go through: the buttons wait
  // for one that arrived later
  const [before, setBefore] = useState<number>()
  // Set when a decision ends and by "try again": the focus moves once, when what
  // followed is on the screen, and no later load moves it
  const focusDue = useRef(false)
  // One reason for the three actions: it stays until a decision is recorded
  const form = useForm<ReasonForm>({
    resolver: zodResolver(reasonForm),
    defaultValues: { reason: "" },
  })
  // What asks for the reason, with the values the person had when it was asked
  const [asked, setAsked] = useState<{
    action: Exclude<Action, "approve">
    seen_fingerprint: string
  }>()
  const [asking, setAsking] = useState(false)
  const opener = useRef<HTMLButtonElement>(null)
  const { mutate, variables, isPending, isSuccess, isError, error } =
    useMutation({
      mutationKey,
      mutationFn: async (body: DecisionCreate) =>
        (
          await CasesService.decideCase({
            path: { id: data.id },
            body,
            timeout: 30_000,
          })
        ).data,
      // Sent now or failed now: never kept for later, never sent again by itself
      networkMode: "always",
      retry: false,
      // In both, a load on its way is dropped: it may hold the case as it was
      onSuccess: async (answer) => {
        form.reset()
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
  // The action on its way, also when the screen was left and opened again
  const [sent] = useMutationState({
    filters: { mutationKey, status: "pending" },
    select: (mutation) => (mutation.state.variables as DecisionCreate).action,
  })
  const sending = sent !== undefined
  // Read from the cache at render: the page's own query can be a render behind
  const loading = useIsFetching({ queryKey }) > 0
  const code = (error as AxiosError<Refusal> | null)?.response?.data?.code
  // Passed on, or no answer to it: a refusal is neither
  const { changed, forget } = useSeenChange(
    data,
    variables?.action === "pass_to_approver" && !code,
  )
  const decidable = data.allowed_actions.length > 0
  // The values on screen are not the ones to decide on: they are from before this
  // page was opened, or from before a decision that did not go through
  const unread = (decidable && !fresh) || (isError && loadedAt === before)
  const offered = decidable && !unread

  // The button that was pressed may be gone, or gone and back: the focus goes to
  // what happened, never to the button
  const note = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!focusDue.current || isPending || loading) return
    // Success can be rendered before its case: the buttons have yet to go
    if (isSuccess && decidable) return
    focusDue.current = false
    if (document.activeElement === document.body) note.current?.focus()
  }, [isPending, loading, isSuccess, decidable])

  const send = (body: DecisionCreate) => {
    forget()
    mutate(body)
  }

  const press = (action: Action, event: MouseEvent<HTMLButtonElement>) => {
    // Not the second click of a double click: the button may have gone and come
    // back under the pointer, with other values. A key's click counts 0
    if (event.detail > 1) return
    // Asked of the cache: a second press can come before the screen changes
    if (queryClient.isMutating({ mutationKey })) return
    const { seen_fingerprint } = data
    if (action === "approve") {
      send({ action, seen_fingerprint })
      return
    }
    opener.current = event.currentTarget
    form.clearErrors()
    setAsked({ action, seen_fingerprint })
    setAsking(true)
  }

  const confirm = ({ reason }: ReasonForm) => {
    // A second Enter: the dialog is closing, or the request is on its way
    if (!asking || !asked || queryClient.isMutating({ mutationKey })) return
    setAsking(false)
    send({ ...asked, reason })
  }

  const recorded: Record<Action, string> = {
    approve: t("decision.approved"),
    reject: t("decision.rejected"),
    send_back: t("decision.sentBack"),
    pass_to_approver: t("decision.passed"),
  }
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
      // It is as tall as a note and, on a phone, two rows of buttons
      className="sticky bottom-0 z-10 flex flex-col gap-3 border-t bg-background py-3 [html:has(&:not(:focus-within))]:scroll-pb-72"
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
            {isSuccess && variables && <p>{recorded[variables.action]}</p>}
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
        <div className="flex flex-wrap items-center justify-between gap-3">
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
          <div className="ml-auto flex flex-wrap justify-end gap-2">
            {ACTIONS.filter((action) =>
              data.allowed_actions.includes(action),
            ).map((action) => {
              const filled =
                action === "approve" || action === "pass_to_approver"
              return (
                <Button
                  key={action}
                  variant={filled ? "default" : "outline"}
                  // Not "disabled", which would drop the focus
                  aria-disabled={sending}
                  className={`h-11 aria-disabled:cursor-wait ${filled ? "min-w-36" : ""}`}
                  onClick={(event) => press(action, event)}
                >
                  {sent === action ? (
                    <Loader2 aria-hidden className="animate-spin" />
                  ) : (
                    action === "approve" && <Check aria-hidden />
                  )}
                  {sent !== action
                    ? words.action[action]
                    : action === "approve"
                      ? t("decision.approving")
                      : t("decision.sending")}
                </Button>
              )
            })}
          </div>
        </div>
      )}
      <Dialog open={asking} onOpenChange={setAsking}>
        {asked && (
          <ReasonDialog
            action={asked.action}
            document={data.document}
            form={form}
            onSend={confirm}
            onCloseAutoFocus={(event) => {
              event.preventDefault()
              // The button may be gone, or gone and back: then what happened
              const button = opener.current
              const target = button?.isConnected ? button : note.current
              target?.focus()
            }}
          />
        )}
      </Dialog>
    </section>
  )
}
