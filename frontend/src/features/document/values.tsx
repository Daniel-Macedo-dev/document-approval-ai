import { useTranslation } from "react-i18next"

import { DateText } from "@/components/Common/DateText"
import { Money } from "@/components/Common/Money"

export const lineOf = (name: string) =>
  Number(/^lines\.(\d+)\./.exec(name)?.[1] ?? 0)

const baseName = (name: string) =>
  name.replace(/^lines\.\d+\./, "").replace(/\.2$/, "")

// How the value of a field, or of a key of a finding, is written
const kinds: Record<string, "money" | "date" | "number" | "percent" | "cnpj"> =
  {}
for (const [kind, names] of [
  [
    "money",
    "amount order_total maximum charged unit_price total line_total freight other_charges taxes discount",
  ],
  ["date", "issue_date due_date valid_from valid_until delivered_on"],
  [
    "number",
    "quantity ordered delivered up_to units line page days items payment_term_days",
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
export const reais = (text: string) =>
  format(text, { style: "currency", currency: "BRL" })
export const percent = (text: string) =>
  `${format(text, { minimumFractionDigits: 2, maximumFractionDigits: 6 })}%`

export function Value({ name, value }: { name: string; value: string }) {
  const kind = kinds[baseName(name)]
  if (kind === "date") return <DateText value={value} />
  if (kind === "cnpj") {
    const cnpj = /^(\d{2})(\d{3})(\d{3})(\d{4})(\d{2})$/
    return value.replace(cnpj, "$1.$2.$3/$4-$5")
  }
  if (!kind || !/^-?\d+(\.\d+)?$/.test(value)) return value
  if (kind === "money") return <Money value={value} />
  if (kind === "percent") return percent(value)
  return format(value, { maximumFractionDigits: 6 })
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
