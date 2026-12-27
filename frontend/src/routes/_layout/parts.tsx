import { createFileRoute } from "@tanstack/react-router"
import { t } from "i18next"
import { useTranslation } from "react-i18next"

import { DateText } from "@/components/Common/DateText"
import { Money } from "@/components/Common/Money"
import { ResultMark } from "@/components/Common/ResultMark"
import { StatusMark } from "@/components/Common/StatusMark"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { type CheckResult, type Status, useWords } from "@/i18n/words"

// The shared parts on one page, for the captures. No screen links here.
export const Route = createFileRoute("/_layout/parts")({
  component: Parts,
  head: () => ({
    meta: [{ title: `${t("parts:pageTitle")} - ${t("app.name")}` }],
  }),
})

function Section(props: { title: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-2">
      <h2 className="text-base font-semibold">{props.title}</h2>
      <div className="flex flex-wrap gap-2 text-sm">{props.children}</div>
    </section>
  )
}

function Parts() {
  const { t } = useTranslation("parts")
  const words = useWords()
  // Invented values
  const rows: [string, string, string, CheckResult][] = [
    [t("paper"), "1840.00", "2027-01-15", "pass"],
    [t("toner"), "12950.9", "2027-02-03", "fail"],
    [t("cleaning"), "96.45", "2027-03-28", "cannot_check"],
  ]
  const lists = [
    [t("roles"), words.role],
    [t("actions"), words.action],
    [t("documents"), words.documentType],
    [t("fields"), words.field],
  ] as const

  return (
    <div className="flex max-w-3xl flex-col gap-6">
      <h1 className="text-xl font-semibold">{t("title")}</h1>
      <Section title={t("results")}>
        {(Object.keys(words.result) as CheckResult[]).map((result) => (
          <ResultMark key={result} result={result} />
        ))}
      </Section>
      <Table className="[&_td]:whitespace-normal [&_td]:px-2 [&_th]:px-2">
        <TableHeader>
          <TableRow>
            <TableHead>{t("item")}</TableHead>
            <TableHead className="text-right">{t("value")}</TableHead>
            <TableHead className="max-sm:hidden">{t("due")}</TableHead>
            <TableHead>{t("result")}</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map(([item, value, due, result]) => (
            <TableRow key={item}>
              <TableCell>{item}</TableCell>
              <TableCell>
                <Money value={value} />
              </TableCell>
              <TableCell className="max-sm:hidden">
                <DateText value={due} />
              </TableCell>
              <TableCell>
                <ResultMark result={result} />
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      <Section title={t("statuses")}>
        {(Object.keys(words.status) as Status[]).map((status) => (
          <StatusMark key={status} status={status} />
        ))}
      </Section>
      {lists.map(([title, list]) => (
        <Section key={title} title={title}>
          {Object.values(list).join(", ")}
        </Section>
      ))}
    </div>
  )
}
