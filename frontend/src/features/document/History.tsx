import { keepPreviousData, useQuery } from "@tanstack/react-query"
import {
  type ColumnDef,
  flexRender,
  tableFeatures,
  useTable,
} from "@tanstack/react-table"
import { useId, useMemo } from "react"
import { useTranslation } from "react-i18next"

import { type Action, CasesService, type HistoryEntry } from "@/client"
import { DateTimeText } from "@/components/Common/DateText"
import { Button } from "@/components/ui/button"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { useWords } from "@/i18n/words"

const features = tableFeatures({})

// On a phone each line is a block. Beside the paper the widths are fixed: a
// long reason would squeeze the other columns to a letter wide
const responsive =
  "[&_td]:px-3 [&_td]:py-2 [&_td]:align-top [&_td]:whitespace-normal [&_td]:[overflow-wrap:anywhere] [&_th]:px-3 [&_th]:whitespace-normal md:[&_table]:table-fixed md:[&_th:nth-child(2)]:w-1/4 md:[&_th:nth-child(3)]:w-[30%] max-md:[&_thead]:sr-only max-md:[&_tbody_tr]:block max-md:[&_tbody_tr]:py-1 max-md:[&_td]:block max-md:[&_td]:py-1"

// New check results can move a case while a person decides on it. The change is
// recorded under that person, right before their refused attempt
const toLine = (entry: HistoryEntry, index: number, all: HistoryEntry[]) => {
  const next = all[index + 1]
  const overtaken =
    entry.event === "status_changed" &&
    entry.actor === "person" &&
    next?.event === "denied" &&
    next.reason === "data_changed" &&
    next.actor === "person" &&
    next.person === entry.person
  return { ...entry, overtaken }
}

type Line = ReturnType<typeof toLine>
type Cell = { row: { original: Line } }

function What({ row: { original: entry } }: Cell) {
  const { t, i18n } = useTranslation("history")
  const words = useWords()
  const status = entry.to && words.status[entry.to]
  const decided: Record<Action, string> = {
    approve: words.status.approved,
    reject: words.status.rejected,
    send_back: words.status.sent_back,
    pass_to_approver: t("event.passed"),
  }
  const what = () => {
    switch (entry.event) {
      case "received":
        return t("event.received")
      case "status_changed":
        if (!status) return t("event.changed")
        if (!entry.overtaken) return t("event.changedTo", { status })
        return entry.person
          ? t("event.whileDeciding", { status, name: entry.person })
          : t("event.whileUnnamed", { status })
      case "decision":
        return entry.action ? decided[entry.action] : t("event.decided")
      case "denied":
        return entry.action
          ? t("event.refused", { action: words.action[entry.action] })
          : t("event.attempt")
    }
  }
  return (
    <>
      <p>{what()}</p>
      {/* The reason of a refusal is a code, of a decision a person's words */}
      {entry.event === "denied" && (
        <p className="text-muted-foreground">
          {i18n.exists(`codes:refusal.${entry.reason}`)
            ? t(`codes:refusal.${entry.reason}`)
            : t("notAccepted")}
        </p>
      )}
      {entry.event === "decision" && entry.reason && (
        <p className="whitespace-pre-line text-muted-foreground">
          <q>{entry.reason}</q>
        </p>
      )}
    </>
  )
}

function Who({ row: { original } }: Cell) {
  const { t } = useTranslation("history")
  // The new results moved the case, not who was deciding
  if (original.overtaken || original.actor === "platform") {
    return t("who.platform")
  }
  if (original.actor === "unknown") return t("who.unknown")
  return original.person ?? t("who.noName")
}

const When = ({ row }: Cell) => <DateTimeText value={row.original.at} />

/** What happened to the case, and who did it. */
export function History({ id, loadedAt }: { id: string; loadedAt: number }) {
  const { t } = useTranslation("history")
  const title = useId()
  // Loaded again with each load of the case, but not under ["cases", id]: the
  // decision waits for, and cancels, what is there
  const { data, isError, isPending, refetch } = useQuery({
    queryKey: ["history", id, loadedAt],
    queryFn: async () =>
      (await CasesService.readCaseHistory({ path: { id }, timeout: 15000 }))
        .data,
    placeholderData: keepPreviousData,
    networkMode: "always",
    retry: false,
  })
  const lines = useMemo(() => (data ?? []).map(toLine), [data])
  const columns: ColumnDef<typeof features, Line>[] = [
    { id: "what", header: t("what"), cell: What },
    { id: "who", header: t("who.column"), cell: Who },
    { id: "when", header: t("when"), cell: When },
  ]
  const table = useTable({ features, data: lines, columns })

  return (
    <section aria-labelledby={title} className="flex flex-col gap-2">
      <h2 id={title} className="text-base font-semibold">
        {t("title")}
      </h2>
      {(isPending || isError) && (
        <p role="status" className="text-sm text-muted-foreground">
          {isError ? t("failed") : t("loading")}
        </p>
      )}
      {isError && (
        <Button
          variant="outline"
          className="h-11 scroll-mt-14 self-start"
          onClick={() => refetch()}
        >
          {t("document:problem.retry")}
        </Button>
      )}
      {!!lines.length && (
        <div className={responsive}>
          <Table>
            <TableHeader>
              {table.getHeaderGroups().map((group) => (
                <TableRow key={group.id} className="hover:bg-transparent">
                  {group.headers.map((header) => (
                    <TableHead key={header.id}>
                      {flexRender(
                        header.column.columnDef.header,
                        header.getContext(),
                      )}
                    </TableHead>
                  ))}
                </TableRow>
              ))}
            </TableHeader>
            <TableBody>
              {table.getRowModel().rows.map((row) => (
                <TableRow key={row.id} className="hover:bg-transparent">
                  {row.getAllCells().map((cell) => (
                    <TableCell key={cell.id}>
                      {flexRender(
                        cell.column.columnDef.cell,
                        cell.getContext(),
                      )}
                    </TableCell>
                  ))}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
    </section>
  )
}
