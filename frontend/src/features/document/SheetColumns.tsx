import {
  useIsFetching,
  useIsMutating,
  useMutation,
  useQueryClient,
} from "@tanstack/react-query"
import type { AxiosError } from "axios"
import { CircleAlert } from "lucide-react"
import { type MouseEvent, useEffect, useRef } from "react"
import { useTranslation } from "react-i18next"

import {
  type Case,
  type CaseSheetColumns,
  CasesService,
  type Refusal,
  type SheetColumnsUpdate,
} from "@/client"
import { LoadingButton } from "@/components/ui/loading-button"
import useAuth from "@/hooks/useAuth"
import { useFieldName } from "./values"

/** Which columns of a sheet were read, and the reviewer's one confirmation. */
export function SheetColumns({
  data,
  columns,
  fresh,
}: {
  data: Case
  columns: CaseSheetColumns
  fresh: boolean
}) {
  const { t } = useTranslation("document")
  const fieldName = useFieldName()
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const queryKey = ["cases", data.id]
  const mutationKey = ["sheet-columns", data.id]
  const { confirmed, ...proposed } = columns
  const { mutate, isSuccess, isError, error } = useMutation({
    mutationKey,
    mutationFn: (body: SheetColumnsUpdate) =>
      CasesService.updateSheetColumns({
        path: { id: data.id },
        body,
        timeout: 30_000,
      }),
    networkMode: "always",
    retry: false,
    onSuccess: async (answer) => {
      await queryClient.cancelQueries({ queryKey })
      queryClient.setQueryData(queryKey, answer.data)
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ["cases"] })
    },
  })
  const sending = useIsMutating({ mutationKey }) > 0
  const loading = useIsFetching({ queryKey }) > 0
  const waiting = data.status === "waiting_review" && !confirmed
  // Confirmed with no quantity column, no quantity would ever count
  const blocked =
    data.supplier_cnpj === null
      ? t("columns.noSupplier")
      : columns.quantity === null && t("columns.noQuantity")
  const roles = ["item", "description", "quantity"] as const
  const letters = Object.fromEntries(
    roles.map((role) => [role, columns[role] ?? t("columns.none")]),
  )
  const code = (error as AxiosError<Refusal> | null)?.response?.data?.code
  const said = !code
    ? t("decision.noAnswer")
    : code === "not_allowed"
      ? t("columns.notAllowed")
      : t(`codes:refusal.${code}`)

  // The button that was pressed may be gone: the focus goes to what happened
  const section = useRef<HTMLElement>(null)
  const note = useRef<HTMLParagraphElement>(null)
  const line = useRef<HTMLParagraphElement>(null)
  const focusDue = useRef(false)
  useEffect(() => {
    // Not before the outcome is known and drawn: "sending" can end before the
    // result arrives, and success can be rendered before its case
    const unknown = !isError && !isSuccess
    if (sending || loading || unknown || (isSuccess && !confirmed)) return
    const target = note.current ?? line.current
    // The case can be a render behind, with the pressed button still focused.
    // Focus that the person has moved elsewhere stays where it is
    const at = document.activeElement
    if (
      focusDue.current &&
      (at === document.body || section.current?.contains(at))
    ) {
      target?.focus()
    }
    focusDue.current = false
  })

  const press = (event: MouseEvent) => {
    if (event.detail > 1 || queryClient.isFetching({ queryKey })) return
    if (queryClient.isMutating({ mutationKey })) return
    focusDue.current = true
    mutate({ columns: proposed, seen_fingerprint: data.seen_fingerprint })
  }

  return (
    <section
      ref={section}
      aria-label={t("columns.title")}
      className="grid gap-2 text-sm"
    >
      <h3 className="font-semibold">{t("columns.title")}</h3>
      {confirmed ? (
        <p ref={line} tabIndex={-1} className="rounded-sm">
          {t("columns.confirmed", letters)}
        </p>
      ) : (
        <>
          <dl className="grid grid-cols-3 gap-2">
            {roles.map((role) => (
              <div key={role} className="min-w-0 px-2">
                <dt className="text-xs text-muted-foreground">
                  {fieldName(role)}
                </dt>
                <dd className="font-medium">{letters[role]}</dd>
              </div>
            ))}
          </dl>
          <p className="text-muted-foreground">
            {t("columns.proposed", {
              count: proposed.header_rows.length,
              rows: proposed.header_rows.join(", "),
            })}
          </p>
        </>
      )}
      {waiting && blocked && <p>{blocked}</p>}
      {waiting && !blocked && fresh && user?.role === "reviewer" && (
        <div className="flex flex-wrap items-center gap-3">
          <LoadingButton
            variant="outline"
            // Read while it sends; the cursor shows only with pointer events
            className="h-11 disabled:pointer-events-auto disabled:cursor-wait disabled:opacity-100"
            loading={sending}
            onClick={press}
          >
            {sending ? t("columns.confirming") : t("columns.confirm")}
          </LoadingButton>
          <p className="min-w-0 flex-1 basis-48 text-muted-foreground">
            {t("columns.wrong")}
          </p>
        </div>
      )}
      {isError && (
        <p
          ref={note}
          tabIndex={-1}
          role="alert"
          className="flex gap-2 rounded-sm font-medium"
        >
          <CircleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
          {said}
        </p>
      )}
    </section>
  )
}
