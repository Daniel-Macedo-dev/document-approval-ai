import { useQuery, useQueryClient } from "@tanstack/react-query"
import { getRouteApi, useRouter } from "@tanstack/react-router"
import {
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
  CircleAlert,
} from "lucide-react"
import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"

import { type CaseList, CasesService } from "@/client"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import useAuth from "@/hooks/useAuth"
import { QueueTable } from "./QueueTable"
import { SendDocument } from "./SendDocument"

const route = getRouteApi("/_layout/")

export function QueuePage() {
  const { t } = useTranslation("home")
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const { page = 1 } = route.useSearch()
  const navigate = route.useNavigate()
  const router = useRouter()
  const setPage = (to: number) =>
    navigate({ search: to > 1 ? { page: to } : {} })
  const { data, isError, isFetching, errorUpdatedAt, refetch } = useQuery({
    queryKey: ["cases", "queue", page],
    // The timeout turns a server that never answers into a failed request
    queryFn: async () =>
      (await CasesService.readCases({ query: { page }, timeout: 15000 })).data,
    refetchInterval: 5000,
    retry: false,
    // With no network the request must fail, not wait in silence
    networkMode: "always",
  })

  // The rows that arrived last stay while another page loads or fails
  const [last, setLast] = useState<CaseList>()
  // The list may have become shorter than the page asked for
  const pages = data && Math.max(Math.ceil(data.total / data.page_size), 1)
  const beyond = pages !== undefined && !isFetching && page > pages
  // It replaces the address, so that going back does not return to it
  useEffect(() => {
    if (beyond && pages) {
      navigate({
        search: pages > 1 ? { page: pages } : {},
        replace: true,
      })
    }
  }, [beyond, pages, navigate])
  if (data && data !== last && page <= (pages ?? 1)) setLast(data)
  const list = data && page <= (pages ?? 1) ? data : last

  // With no rows for this page, a new request forgets the error of the one
  // before: only its time says that it failed
  const failing = isError || (!data && errorUpdatedAt > 0)
  const [stale, setStale] = useState(false)
  if (failing !== stale && (failing || !isFetching)) setStale(failing)

  // After a failure the page asked for is not the one shown. Setting it again
  // changes nothing, so the request is sent again
  const goTo = (to: number) => {
    if (to === page) refetch()
    else setPage(to)
  }

  const reload = () => {
    queryClient.invalidateQueries({ queryKey: ["cases", "queue"] })
  }
  // The new document is the newest one, so it is on the first page. This screen
  // stays while the next one loads: only the history already has its address
  const showSent = () => {
    if (router.history.location.pathname === "/") setPage(1)
  }

  return (
    <div className="flex flex-col gap-4">
      <h1 className="sr-only">{t("pageTitle")}</h1>
      {user?.role === "sender" && (
        <SendDocument onSent={reload} onSentInView={showSent} />
      )}
      {list ? (
        <>
          <div role="status">{stale && <Problem text={t("stale")} />}</div>
          {list.total === 0 ? (
            <p className="rounded-lg border px-4 py-16 text-center text-sm text-muted-foreground">
              {t("empty")}
            </p>
          ) : (
            <QueueTable rows={list.items} />
          )}
          {list.total > list.page_size && <Paging list={list} onPage={goTo} />}
        </>
      ) : failing ? (
        <div role="alert" className="flex flex-col items-start gap-4">
          <Problem text={t("problem")} />
          <Button onClick={() => refetch()}>{t("retry")}</Button>
        </div>
      ) : (
        <div role="status" className="flex flex-col gap-2">
          <span className="sr-only">{t("loading")}</span>
          {[1, 2, 3, 4, 5].map((row) => (
            <Skeleton key={row} className="h-14 w-full max-md:h-36" />
          ))}
        </div>
      )}
    </div>
  )
}

function Problem({ text }: { text: string }) {
  return (
    <p className="flex items-center gap-2 text-sm font-medium">
      <CircleAlert aria-hidden className="size-4 shrink-0" />
      {text}
    </p>
  )
}

// The server holds the other pages, so the paging of DataTable does not fit
function Paging({
  list,
  onPage,
}: {
  list: CaseList
  onPage: (page: number) => void
}) {
  const { t } = useTranslation()
  const pages = Math.ceil(list.total / list.page_size)
  const before = (list.page - 1) * list.page_size
  // Counted from the page shown, which may not be the one asked for
  const steps = [
    [t("pagination.first"), ChevronsLeft, 1, list.page <= 1],
    [t("pagination.previous"), ChevronLeft, list.page - 1, list.page <= 1],
    [t("pagination.next"), ChevronRight, list.page + 1, list.page >= pages],
    [t("pagination.last"), ChevronsRight, pages, list.page >= pages],
  ] as const

  return (
    <div className="flex flex-wrap items-center justify-between gap-4 text-sm text-muted-foreground tabular-nums">
      <p>
        {t("pagination.showing", {
          from: before + 1,
          to: before + list.items.length,
          total: list.total,
        })}
      </p>
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
        <p>{t("pagination.pageOf", { page: list.page, pages })}</p>
        <div className="flex items-center gap-x-1">
          {steps.map(([label, Icon, to, disabled]) => (
            <Button
              key={label}
              variant="outline"
              size="sm"
              className="size-10 p-0"
              onClick={() => onPage(to)}
              disabled={disabled}
            >
              <span className="sr-only">{label}</span>
              <Icon className="h-4 w-4" />
            </Button>
          ))}
        </div>
      </div>
    </div>
  )
}
