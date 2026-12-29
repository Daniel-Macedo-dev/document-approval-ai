import { Link } from "@tanstack/react-router"
import { useTranslation } from "react-i18next"

import type { CaseRow } from "@/client"
import { DateTimeText } from "@/components/Common/DateText"
import { Money } from "@/components/Common/Money"
import { StatusMark } from "@/components/Common/StatusMark"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { useWords } from "@/i18n/words"

const head = "normal-case tracking-normal"
// Cells wrap, also inside a long word; on a phone they are lines of a block
const cell = "whitespace-normal [overflow-wrap:anywhere] align-top max-md:p-0"
const line = `${cell} max-md:col-span-2`

export function QueueTable({ rows }: { rows: CaseRow[] }) {
  const { t } = useTranslation("home")

  return (
    <Table className="max-md:block">
      <TableHeader className="max-md:sr-only">
        <TableRow className="hover:bg-transparent">
          <TableHead className={head}>{t("column.document")}</TableHead>
          <TableHead className={head}>{t("column.supplier")}</TableHead>
          <TableHead className={`${head} text-right`}>
            {t("column.total")}
          </TableHead>
          <TableHead className={head}>{t("column.sender")}</TableHead>
          <TableHead className={head}>{t("column.received")}</TableHead>
          <TableHead className={head}>{t("column.status")}</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody className="max-md:block">
        {rows.map((row) => (
          <Row key={row.id} row={row} />
        ))}
      </TableBody>
    </Table>
  )
}

function Row({ row }: { row: CaseRow }) {
  const { t } = useTranslation("home")
  const words = useWords()
  const early = ["received", "reading", "checking"].includes(row.status)
  const waits = ["waiting_review", "waiting_approval"].includes(row.status)
  // Two checks may give the same reason
  const [reason, ...others] = [
    ...new Set(row.reasons.map((failed) => failed.reason)),
  ]
  const quiet = (text: string) => (
    <span className="whitespace-nowrap text-muted-foreground">{text}</span>
  )
  // What is not read yet is not called missing
  const missing = quiet(early ? "—" : t("common:notInformed"))
  // A phone has no column heads
  const label = (text: string) => (
    <span className="mr-1 text-muted-foreground md:hidden">{text}</span>
  )

  return (
    <TableRow className="relative max-md:grid max-md:grid-cols-[minmax(0,1fr)_auto] max-md:gap-x-3 max-md:gap-y-1 max-md:px-4 max-md:py-3">
      <TableCell className={`${cell} font-medium max-md:order-1`}>
        {/* The one link of the row, stretched over all of it */}
        <Link
          to="/cases/$id"
          params={{ id: row.id }}
          className="underline-offset-4 after:absolute after:inset-0 hover:underline focus-visible:outline-hidden focus-visible:after:outline-2 focus-visible:after:-outline-offset-2 focus-visible:after:outline-ring"
        >
          {words.documentType[row.type]} {row.number?.trim() || missing}
        </Link>
      </TableCell>
      <TableCell className={`${line} max-md:order-4`}>
        {row.supplier_name?.trim() || (
          <>
            {label(t("column.supplier"))}
            {missing}
          </>
        )}
      </TableCell>
      <TableCell className={`${cell} text-right max-md:order-2`}>
        {/* Only an invoice has a total */}
        {row.type === "invoice" && row.total?.trim() ? (
          <Money value={row.total} />
        ) : (
          <>
            {label(t("column.total"))}
            {row.type === "invoice" ? missing : quiet("—")}
          </>
        )}
      </TableCell>
      <TableCell className={`${line} max-md:order-5`}>
        {label(t("column.sender"))}
        {row.sender.name?.trim() || quiet(t("common:notInformed"))}
      </TableCell>
      <TableCell className={`${line} max-md:order-6 md:whitespace-nowrap`}>
        {label(t("column.received"))}
        <DateTimeText value={row.received_at} />
      </TableCell>
      <TableCell className={`${line} max-md:order-3`}>
        <StatusMark status={row.status} />
        {waits && reason && (
          <p className="mt-1 text-muted-foreground">
            {t(`codes:reason.${reason}`)}
            {others.length > 0 && ` ${t("more", { number: others.length })}`}
          </p>
        )}
      </TableCell>
    </TableRow>
  )
}
