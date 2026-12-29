import {
  type ColumnDef,
  flexRender,
  tableFeatures,
  useTable,
} from "@tanstack/react-table"
import { CircleHelp, CircleSlash } from "lucide-react"
import { Fragment, type ReactNode, useMemo } from "react"
import { useTranslation } from "react-i18next"

import type { ReadField } from "@/client"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { useWords } from "@/i18n/words"
import { cn } from "@/lib/utils"
import { lineOf, useFieldName, Value } from "./values"

const features = tableFeatures({})

// Never green, red or amber: those are only for check results
const icons = { found: null, unclear: CircleHelp, missing: CircleSlash }

// On a phone each row is a block: the name, then the value and its state
const responsive =
  "[&_td]:px-3 [&_td]:py-2 [&_td]:whitespace-normal [&_th]:px-3 max-md:[&_thead]:sr-only max-md:[&_tbody_tr]:flex max-md:[&_tbody_tr]:flex-wrap max-md:[&_tbody_tr]:items-center max-md:[&_td]:py-1 max-md:[&_td:first-child]:w-full max-md:[&_td:nth-child(2)]:flex-1 max-md:[&_td:nth-child(2)]:text-left max-md:[&_td:nth-child(2)>span]:text-left"

export function Fields({
  fields,
  selected,
  onSelect,
}: {
  fields: ReadField[]
  selected?: string
  /** `from` is the button of the row, to give the focus back to. */
  onSelect: (field: ReadField, from: HTMLElement) => void
}) {
  const { t } = useTranslation("document")
  const words = useWords()
  const fieldName = useFieldName()
  // The header of the document first, then item by item
  const data = useMemo(
    () => [...fields].sort((a, b) => lineOf(a.name) - lineOf(b.name)),
    [fields],
  )

  const columns: ColumnDef<typeof features, ReadField>[] = [
    {
      id: "name",
      header: () => t("table.name"),
      cell: ({ row: { original } }) => (
        <button
          type="button"
          className="min-h-6 rounded-sm text-left"
          aria-current={selected === original.name || undefined}
        >
          {fieldName(original.name)}
        </button>
      ),
    },
    {
      id: "value",
      header: () => (
        <span className="block text-right">{t("table.value")}</span>
      ),
      // A value that was not read well is shown as printed, never formatted
      cell: ({ row: { original } }) => {
        const { name, state, value, original_text } = original
        if (state === "unclear" && original_text) {
          return <span className="whitespace-pre-wrap">{original_text}</span>
        }
        if (state !== "found" || value === null) {
          return (
            <span className="text-muted-foreground">
              {t("common:notInformed")}
            </span>
          )
        }
        return <Value name={name} value={value} />
      },
    },
    {
      id: "state",
      header: () => t("table.state"),
      cell: ({ row: { original } }) => {
        const Icon = icons[original.state]
        return (
          <span
            className={cn(
              "inline-flex items-center gap-1 whitespace-nowrap",
              Icon ? "font-semibold" : "text-muted-foreground",
            )}
          >
            {Icon && <Icon aria-hidden className="size-3.5" />}
            {words.field[original.state]}
          </span>
        )
      },
    },
  ]
  const table = useTable({
    features,
    data,
    columns,
    getRowId: (field) => field.name,
  })
  const rows = table.getRowModel().rows

  if (!fields.length) {
    return <p className="text-sm text-muted-foreground">{t("table.none")}</p>
  }
  return (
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
          {rows.map((row, index) => {
            const line = lineOf(row.original.name)
            const before = rows[index - 1]?.original.name ?? ""
            const isSelected = selected === row.original.name
            return (
              <Fragment key={row.id}>
                {line !== lineOf(before) && (
                  <TableRow className="bg-muted/50">
                    <TableHead
                      colSpan={columns.length}
                      className="h-8 max-md:flex max-md:w-full max-md:items-center"
                    >
                      {t("table.item", { line })}
                    </TableHead>
                  </TableRow>
                )}
                <TableRow
                  className={cn(
                    "scroll-mt-14 cursor-pointer",
                    isSelected &&
                      "bg-muted font-semibold shadow-[inset_3px_0_0_var(--primary)] hover:bg-muted [&>td:first-child]:shadow-[inset_3px_0_0_var(--primary)]",
                  )}
                  onClick={(event) => {
                    const line = event.currentTarget
                    onSelect(row.original, line.querySelector("button")!)
                    line.scrollIntoView({ block: "nearest" })
                  }}
                >
                  {row.getAllCells().map((cell) => (
                    <TableCell
                      key={cell.id}
                      className={cn(
                        cell.column.id === "value" &&
                          "text-right tabular-nums [overflow-wrap:anywhere]",
                      )}
                    >
                      {/* Called, not mounted as a component: flexRender
                          would remount the cell, and its button lose the
                          focus, each time the columns are made again */}
                      {(
                        cell.column.columnDef.cell as (
                          context: ReturnType<typeof cell.getContext>,
                        ) => ReactNode
                      )(cell.getContext())}
                    </TableCell>
                  ))}
                </TableRow>
              </Fragment>
            )
          })}
        </TableBody>
      </Table>
    </div>
  )
}
