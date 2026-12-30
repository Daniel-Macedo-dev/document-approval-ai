import { useQuery } from "@tanstack/react-query"
import { tableFeatures, useTable } from "@tanstack/react-table"
import { CircleAlert, Download, Loader2 } from "lucide-react"
import { useEffect, useRef } from "react"
import { useTranslation } from "react-i18next"

import { type Case, DocumentsService, type ReadField } from "@/client"
import { Button } from "@/components/ui/button"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { SheetColumns } from "./SheetColumns"
import { fieldSelection, markedNames, type Selection } from "./selection"
import { lineOf, ReadValue, StateMark, useFieldName } from "./values"

const features = tableFeatures({})

function Heading({ id, name }: { id: string; name: string }) {
  const { t } = useTranslation("document")
  const { refetch, isFetching, isError } = useQuery({
    queryKey: ["documents", id, "download"],
    queryFn: async () => {
      const { data } = await DocumentsService.readDocumentFile({ path: { id } })
      const link = document.createElement("a")
      link.href = URL.createObjectURL(data as Blob)
      link.download = name
      link.click()
      setTimeout(() => URL.revokeObjectURL(link.href), 10_000)
      return null
    },
    // Asked for only by the button. With no network it fails, at once
    enabled: false,
    retry: false,
    networkMode: "always",
  })
  const Icon = isFetching ? Loader2 : Download
  return (
    <div className="flex flex-wrap items-start justify-between gap-3">
      <h2 id="sheet-title" className="text-base font-semibold">
        {t("sheet.title")}
      </h2>
      <Button
        variant="outline"
        // Not "disabled", which would drop the focus
        aria-disabled={isFetching}
        className="h-11 aria-disabled:cursor-wait"
        // A second press joins the request that is on its way
        onClick={() => refetch({ cancelRefetch: false })}
      >
        <Icon aria-hidden className={isFetching ? "animate-spin" : ""} />
        {isFetching
          ? t("sheet.downloading")
          : t(isError ? "problem.retry" : "sheet.download")}
      </Button>
      {isError && !isFetching && (
        <p role="alert" className="flex w-full gap-2 text-sm font-medium">
          <CircleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
          {t("sheet.failed")}
        </p>
      )}
    </div>
  )
}

/** In place of the paper of a delivery sheet: the lines read, and their cells. */
export function Sheet({
  data,
  fresh,
  selection,
  onSelect,
}: {
  data: Case
  fresh: boolean
  selection?: Selection
  onSelect: (selection: Selection) => void
}) {
  const { t } = useTranslation("document")
  const fieldName = useFieldName()
  const marked = markedNames(data.checks, selection?.key)
  const header = data.fields.filter((f) => /^(delivered|order)_/.test(f.name))
  const fields = new Map(data.fields.map((field) => [field.name, field]))
  const lines = [...new Set(data.fields.map(({ name }) => lineOf(name)))]
    .filter(Boolean)
    .sort((a, b) => a - b)
    .map((line) => ({ line }))

  const section = useRef<HTMLElement>(null)
  const opened = useRef(selection)
  const isCheck = data.checks.some(({ rule }) => rule === selection?.key)
  useEffect(() => {
    // The page does not jump to what it opened with
    if (selection === opened.current) return
    const block = section.current!
    const find = (part: string) => block.querySelector(`${part}[aria-current]`)
    // The lines first; a check with nothing to mark still brings the block
    const target = find("tbody ") ?? find("") ?? (isCheck ? block : null)
    target?.scrollIntoView({ block: "nearest" })
  }, [selection, isCheck])

  const value = (field?: ReadField) =>
    field && (
      <button
        type="button"
        aria-current={marked.includes(field.name) || undefined}
        className="flex min-h-11 w-full min-w-[7ch] scroll-mt-14 flex-col items-start rounded-sm px-2 py-1 text-left tabular-nums [overflow-wrap:anywhere] hover:bg-muted/50 aria-[current=true]:bg-muted aria-[current=true]:font-semibold aria-[current=true]:shadow-[inset_3px_0_0_var(--primary)]"
        onClick={() => onSelect(fieldSelection(field))}
      >
        <ReadValue field={field} />
        {field.state === "unclear" && <StateMark state="unclear" />}
        {field.cell && (
          <span className="text-xs font-normal text-muted-foreground">
            {t("sheet.cell", { cell: field.cell })}
          </span>
        )}
      </button>
    )

  const columns = [
    { id: "line", header: t("key.line") },
    { id: "item", header: fieldName("item") },
    { id: "description", header: fieldName("description") },
    { id: "quantity", header: fieldName("quantity") },
  ]
  const table = useTable({ features, data: lines, columns })

  return (
    <section
      ref={section}
      aria-labelledby="sheet-title"
      // The table's own box is what scrolls, under a header that stays
      className="flex scroll-mt-14 flex-col gap-3 lg:sticky lg:top-16 lg:max-h-[calc(100dvh-10rem)] [&_td]:px-1 [&_td]:py-1 [&_td]:align-top [&_td]:whitespace-normal [&_th]:sticky [&_th]:top-0 [&_th]:bg-muted [&_th]:px-3 [&_th]:whitespace-normal"
    >
      <Heading id={data.document.id} name={data.document.file_name} />
      <dl className="flex flex-wrap gap-x-4 gap-y-2 text-sm">
        {header.map((field) => (
          <div key={field.name} className="min-w-0">
            <dt className="px-2 text-xs text-muted-foreground">
              {fieldName(field.name)}
            </dt>
            <dd>{value(field)}</dd>
          </div>
        ))}
      </dl>
      {data.sheet_columns && (
        <SheetColumns data={data} columns={data.sheet_columns} fresh={fresh} />
      )}
      {lines.length ? (
        <Table aria-labelledby="sheet-title">
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              {columns.map(({ id, header }) => (
                <TableHead key={id}>{header}</TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {table.getRowModel().rows.map((row) => {
              const { line } = row.original
              return (
                <TableRow key={row.id} className="hover:bg-transparent">
                  {row.getAllCells().map(({ id, column }) => (
                    <TableCell key={id}>
                      {column.id === "line" ? (
                        <span className="px-2">{line}</span>
                      ) : (
                        value(fields.get(`lines.${line}.${column.id}`))
                      )}
                    </TableCell>
                  ))}
                </TableRow>
              )
            })}
          </TableBody>
        </Table>
      ) : (
        <p className="text-sm text-muted-foreground">{t("sheet.noLines")}</p>
      )}
    </section>
  )
}
