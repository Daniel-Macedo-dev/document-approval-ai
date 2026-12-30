import { useQuery } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import type { AxiosError } from "axios"
import { Code, EyeOff, FileText, Sparkles, X } from "lucide-react"
import { useId, useRef, useState, useSyncExternalStore } from "react"
import { useTranslation } from "react-i18next"

import { type Case, CasesService, type Refusal } from "@/client"
import { Money } from "@/components/Common/Money"
import { StatusMark } from "@/components/Common/StatusMark"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogTitle,
} from "@/components/ui/dialog"
import { Skeleton } from "@/components/ui/skeleton"
import { useWords } from "@/i18n/words"
import { Checks } from "./Checks"
import { Decision } from "./Decision"
import { Fields } from "./Fields"
import { History } from "./History"
import { Paper } from "./Paper"
import { Sheet } from "./Sheet"
import { checkSelection, fieldSelection, type Selection } from "./selection"
import { lineOf } from "./values"
import { Why } from "./Why"

// Where the paper stands beside the evidence (Tailwind's "lg")
const wideScreen = window.matchMedia("(min-width: 1024px)")
const useWide = () =>
  useSyncExternalStore(
    (changed) => {
      wideScreen.addEventListener("change", changed)
      return () => wideScreen.removeEventListener("change", changed)
    },
    () => wideScreen.matches,
  )

const inProgress = (data?: Case) =>
  data !== undefined &&
  ["received", "reading", "checking"].includes(data.status)

// An approved invoice goes on until it is posted, and the page follows it
const posting = (data?: Case) =>
  data?.document.type === "invoice" &&
  ["approved", "posting"].includes(data.status)

// Values that wait for a decision are not swapped under who reads them: the
// server refuses a decision on old ones, and the screen says so
const mayReload = (data?: Case) => !data?.allowed_actions.length

// The server refuses a case that is not there, or not to be seen, with a 403 and
// its code; 422 is the answer to an id that is not one
const isMissing = (error: unknown) => {
  const answer = (error as AxiosError<Partial<Refusal>>).response
  return answer?.data?.code === "not_found" || answer?.status === 422
}
const isRefused = (error: unknown) =>
  (error as AxiosError).response?.status === 403

export function DocumentPage({ id }: { id: string }) {
  const { t } = useTranslation("document")
  // Values kept from an earlier visit are older than this. The route mounts the
  // page again for each case
  const [openedAt] = useState(Date.now)
  const { data, error, dataUpdatedAt, refetch } = useQuery({
    queryKey: ["cases", id],
    // The timeout turns a server that never answers into a failed request
    queryFn: async () =>
      (await CasesService.readCase({ path: { id }, timeout: 15000 })).data,
    retry: (count, error) =>
      !isMissing(error) && !isRefused(error) && count < 2,
    refetchInterval: ({ state }) =>
      inProgress(state.data) || posting(state.data) ? 3000 : false,
    refetchOnWindowFocus: ({ state }) => mayReload(state.data),
    refetchOnReconnect: ({ state }) => mayReload(state.data),
    // With no network the request must fail, not wait in silence
    networkMode: "always",
  })

  if (data && !inProgress(data)) {
    return (
      <CaseView
        data={data}
        loadedAt={dataUpdatedAt}
        fresh={dataUpdatedAt >= openedAt}
      />
    )
  }
  if (data) {
    return (
      <div className="flex flex-col gap-6">
        <Title data={data} />
        <p role="status" className="max-w-prose text-2xl font-semibold">
          {t("reading")}
        </p>
      </div>
    )
  }
  if (!error) {
    return (
      <div role="status" className="flex max-w-xl flex-col gap-4">
        <span className="sr-only">{t("loading")}</span>
        <h1 className="text-xl font-semibold">{t("pageTitle")}</h1>
        <Skeleton className="h-20 w-full" />
        <Skeleton className="h-64 w-full" />
      </div>
    )
  }
  return (
    <div role="alert" className="flex flex-col items-start gap-4">
      <h1 className="text-xl font-semibold">
        {isMissing(error)
          ? t("problem.missing")
          : isRefused(error)
            ? t("common:server.noPermission")
            : t("problem.server")}
      </h1>
      {isMissing(error) || isRefused(error) ? (
        <Button asChild>
          <Link to="/">{t("common:notFound.home")}</Link>
        </Button>
      ) : (
        <Button onClick={() => refetch()}>{t("problem.retry")}</Button>
      )}
    </div>
  )
}

function Title({ data }: { data: Case }) {
  const { t } = useTranslation("document")
  const words = useWords()
  const { document: sent, status } = data
  return (
    <header className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2">
      <div className="min-w-0 [overflow-wrap:anywhere]">
        <h1 className="text-xl font-semibold">
          {words.documentType[sent.type]} {sent.number}
        </h1>
        {!inProgress(data) && (
          <p className="text-sm text-muted-foreground">
            {data.supplier_name ?? t("common:notInformed")}
          </p>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-3">
        {/* Only an invoice has a total */}
        {!inProgress(data) && sent.type === "invoice" && (
          <div className="flex items-baseline gap-2">
            <span className="text-sm text-muted-foreground">{t("total")}</span>
            <span className="text-xl font-semibold">
              <Money value={data.total} />
            </span>
          </div>
        )}
        <StatusMark status={status} />
      </div>
    </header>
  )
}

// Text the file holds and the page does not show: told calmly, in neutral
function HiddenWords({ found }: { found: Case["hidden_text"] }) {
  const { t } = useTranslation("document")
  if (!found.length) return null
  return (
    <section className="flex gap-3 rounded-md border bg-muted p-3 text-sm">
      <EyeOff aria-hidden className="mt-0.5 size-4 shrink-0" />
      <div className="min-w-0 [overflow-wrap:anywhere]">
        <h2 className="font-semibold">{t("hidden.title")}</h2>
        <ul>
          {found.map(({ page, words }, index) => (
            <li key={index} className="pt-1">
              {t("hidden.page", { page })} <q>{words}</q>
            </li>
          ))}
        </ul>
      </div>
    </section>
  )
}

// The stored text of why a case waits, under who wrote it. A decided case still
// carries it, and no longer shows it
function Explained({ data: { status, explanation } }: { data: Case }) {
  const { t } = useTranslation("document")
  const title = useId()
  const waits = status === "waiting_review" || status === "waiting_approval"
  if (!waits || !explanation) return null
  const byModel = explanation.source === "model"
  const Icon = byModel ? Sparkles : Code
  return (
    <Alert
      role="note"
      aria-labelledby={title}
      className="min-w-0 rounded-md bg-muted [overflow-wrap:anywhere]"
    >
      <Icon aria-hidden />
      <AlertTitle id={title} className="line-clamp-none min-w-0">
        {byModel ? t("explanation.model") : t("explanation.code")}
      </AlertTitle>
      {/* The server writes it in Portuguese, whatever the screen's language */}
      <AlertDescription lang="pt-BR" className="min-w-0">
        {explanation.text}
      </AlertDescription>
    </Alert>
  )
}

function CaseView({
  data,
  ...load
}: {
  data: Case
  loadedAt: number
  fresh: boolean
}) {
  const { t } = useTranslation("document")
  // One state for what is selected and its place on the paper. It opens on the
  // first check that is not a pass
  const [selection, setSelection] = useState<Selection | undefined>(() => {
    const first = data.checks.find((check) => check.result !== "pass")
    return first && checkSelection(first, data.fields)
  })
  // On a narrow screen the paper is not there until it is asked for
  const wide = useWide()
  const [open, setOpen] = useState(false)
  const opener = useRef<HTMLElement>(null)
  const openPaper = (from: HTMLElement) => {
    opener.current = from
    setOpen(true)
  }
  const selectCheck = (check: Case["checks"][number]) =>
    setSelection(checkSelection(check, data.fields))
  const isSheet = data.document.type === "delivery_sheet"
  const sheet = isSheet && (
    <Sheet
      data={data}
      fresh={load.fresh}
      selection={selection}
      onSelect={setSelection}
    />
  )

  return (
    <div className="flex flex-col gap-6">
      <Title data={data} />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,3fr)_minmax(400px,2fr)]">
        <div className="flex min-w-0 flex-col gap-6">
          <Why data={data} />
          {!wide &&
            (sheet || (
              <Button
                variant="outline"
                className="h-11 self-start"
                onClick={(event) => openPaper(event.currentTarget)}
              >
                <FileText aria-hidden />
                {t("paper.view")}
              </Button>
            ))}
          <HiddenWords found={data.hidden_text} />
          <section className="flex flex-col gap-2">
            <h2 className="text-base font-semibold">{t("checks.title")}</h2>
            <Explained data={data} />
            <Checks
              checks={data.checks}
              selected={selection?.key}
              onSelect={selectCheck}
              onShow={
                wide || isSheet
                  ? undefined
                  : (check, from) => {
                      selectCheck(check)
                      openPaper(from)
                    }
              }
            />
          </section>
          <section className="flex flex-col gap-2">
            <h2 className="text-base font-semibold">{t("table.title")}</h2>
            <Fields
              fields={data.fields.filter((f) => !isSheet || !lineOf(f.name))}
              selected={selection?.key}
              onSelect={(field, from) => {
                setSelection(fieldSelection(field))
                if (!wide && !isSheet) openPaper(from)
              }}
            />
          </section>
          <History id={data.id} loadedAt={load.loadedAt} />
          <Decision data={data} {...load} />
        </div>
        {wide && (
          <div className="order-first min-w-0">
            {sheet || (
              <div className="sticky top-16 mx-auto flex max-w-[calc((100dvh-7rem)*210/297)] flex-col gap-2">
                <Paper
                  documentId={data.document.id}
                  selection={selection}
                  className="aspect-[210/297] w-full"
                />
              </div>
            )}
          </div>
        )}
      </div>
      {!wide && !isSheet && (
        <Dialog open={open} onOpenChange={setOpen}>
          <DialogContent
            showCloseButton={false}
            aria-describedby={undefined}
            className="flex h-dvh max-w-none flex-col gap-2 rounded-none border-0 p-2 sm:max-w-none"
            // With a menu of the viewer open, Escape closes only that menu.
            // Its own handler leaves a prevented key alone, so it is closed
            // with its button. This depends on the viewer's markup
            onEscapeKeyDown={(event) => {
              // Here the paper in the dialog is the only one on the page
              const menu = document
                .querySelector("embedpdf-viewer")
                ?.shadowRoot?.querySelector<HTMLElement>(
                  '[aria-haspopup][aria-expanded="true"]',
                )
              if (!menu) return
              event.preventDefault()
              menu.click()
              menu.focus()
            }}
            onCloseAutoFocus={(event) => {
              event.preventDefault()
              opener.current?.focus()
            }}
          >
            <div className="flex items-center justify-between gap-2 pl-2">
              <DialogTitle className="text-base">
                {t("paper.title")}
              </DialogTitle>
              <DialogClose asChild>
                <Button variant="ghost" className="h-11">
                  <X aria-hidden />
                  {t("paper.close")}
                </Button>
              </DialogClose>
            </div>
            <Paper
              documentId={data.document.id}
              selection={selection}
              className="min-h-0 flex-1"
            />
            {/* The focus trap does not see inside the viewer: without a
                button after it, "Fechar" is first and last, and Tab stays */}
            <div className="sr-only focus-within:not-sr-only">
              <DialogClose asChild>
                <Button variant="outline" className="h-11 w-full">
                  {t("paper.back")}
                </Button>
              </DialogClose>
            </div>
          </DialogContent>
        </Dialog>
      )}
    </div>
  )
}
