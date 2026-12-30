import { CircleHelp, CircleSlash } from "lucide-react"
import { useTranslation } from "react-i18next"

import type { ReadField } from "@/client"
import { DateText } from "@/components/Common/DateText"
import { useWords } from "@/i18n/words"
import { cn } from "@/lib/utils"

// Never green, red or amber: those are only for check results
const icons = { found: null, unclear: CircleHelp, missing: CircleSlash }

// A value that was not read well is shown as printed, never formatted
export function ReadValue({ field }: { field: ReadField }) {
  const { t } = useTranslation()
  const { name, state, value, original_text } = field
  if (state === "unclear" && original_text) {
    return <span className="whitespace-pre-wrap">{original_text}</span>
  }
  if (state !== "found" || value === null) {
    return <span className="text-muted-foreground">{t("notInformed")}</span>
  }
  return <Value name={name} value={value} />
}

export function StateMark({ state }: { state: ReadField["state"] }) {
  const words = useWords()
  const Icon = icons[state]
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 whitespace-nowrap",
        Icon ? "font-semibold" : "text-muted-foreground",
      )}
    >
      {Icon && <Icon aria-hidden className="size-3.5" />}
      {words.field[state]}
    </span>
  )
}

export const lineOf = (name: string) =>
  Number(/^lines\.(\d+)\./.exec(name)?.[1] ?? 0)

const baseName = (name: string) =>
  name.replace(/^lines\.\d+\./, "").replace(/\.2$/, "")

// How the value of a field, or of a key of a finding, is written
type Kind = "money" | "date" | "datetime" | "number" | "percent" | "cnpj"
const kinds: Record<string, Kind> = {}
for (const [kind, names] of [
  [
    "money",
    "amount order_total maximum charged unit_price total line_total freight other_charges taxes discount",
  ],
  [
    "date",
    "issue_date due_date valid_from valid_until delivered_on payment_date",
  ],
  ["datetime", "received_at"],
  [
    "number",
    "quantity ordered delivered up_to units line page days items payment_term_days sum already_counted",
  ],
  ["percent", "percent"],
  ["cnpj", "supplier_cnpj recipient_cnpj"],
] as const) {
  for (const name of names.split(" ")) kinds[name] = kind
}

// The decimal text goes to Intl as it is, so it never becomes a float (the cast
// is only for the older type definition)
const format = (text: string, options: Intl.NumberFormatOptions) =>
  new Intl.NumberFormat("pt-BR", options).format(text as unknown as number)
// A unit price has up to 6 decimals: rounded to 2 it would be another price
export const reais = (text: string) =>
  format(text, {
    style: "currency",
    currency: "BRL",
    minimumFractionDigits: 2,
    maximumFractionDigits: 6,
  })
export const percent = (text: string) =>
  `${format(text, { minimumFractionDigits: 2, maximumFractionDigits: 6 })}%`
export const decimal = (text: string) =>
  format(text, { maximumFractionDigits: 6 })

export function Value({ name, value }: { name: string; value: string }) {
  const { i18n } = useTranslation()
  const kind = kinds[baseName(name)]
  if (kind === "date") return <DateText value={value} />
  if (kind === "datetime") {
    // With no hour it stays a date: read as a moment, it could change day
    if (!value.includes("T") || Number.isNaN(Date.parse(value))) {
      return <DateText value={value} />
    }
    return new Intl.DateTimeFormat(i18n.language, {
      day: "2-digit",
      month: i18n.language === "pt-BR" ? "2-digit" : "short",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    }).format(new Date(value))
  }
  if (kind === "cnpj") {
    const cnpj = /^(\d{2})(\d{3})(\d{3})(\d{4})(\d{2})$/
    return value.replace(cnpj, "$1.$2.$3/$4-$5")
  }
  if (!kind || !/^-?\d+(\.\d+)?$/.test(value)) return value
  if (kind === "money") {
    return (
      <span className="block whitespace-nowrap text-right tabular-nums">
        {reais(value)}
      </span>
    )
  }
  if (kind === "percent") return percent(value)
  return decimal(value)
}

export function useFieldName() {
  const { t, i18n } = useTranslation("document")
  return (name: string) => {
    const base = baseName(name)
    if (!i18n.exists(`fields:${base}`)) return t("field.other", { key: name })
    const label = t(`fields:${base}`)
    return name.endsWith(".2") ? t("field.second", { name: label }) : label
  }
}

// The name of a field outside the table, where the item of a line must be said
export function useLineFieldName() {
  const { t } = useTranslation("document")
  const fieldName = useFieldName()
  return (name: string) => {
    const line = lineOf(name)
    return line
      ? t("field.inLine", { name: fieldName(name), line })
      : fieldName(name)
  }
}

// What a check could not know, in words; nothing for a name with no words yet
export function useMissingName() {
  const { t, i18n } = useTranslation("document")
  const fieldName = useLineFieldName()
  return (missing: string) => {
    if (i18n.exists(`document:missing.${missing}`)) {
      return t(`missing.${missing}`)
    }
    const item = /^delivery of (.+)$/.exec(missing)?.[1]
    if (item) return t("missing.delivery", { item })
    if (i18n.exists(`fields:${baseName(missing)}`)) return fieldName(missing)
  }
}
