import { useTranslation } from "react-i18next"

// `value` is a calendar date, yyyy-mm-dd: read as UTC so the day never shifts.
// Anything else comes back as it came: a browser would guess at "10/11/2026"
export function formatDate(value: string, language: string) {
  const date = new Date(value)
  const isDate = /^\d{4}-\d{2}-\d{2}$/.test(value)
  if (!isDate || Number.isNaN(date.getTime())) return value
  // "2026-02-30" would be read as 2 March: a day that does not exist stays text
  if (date.toISOString().slice(0, 10) !== value) return value
  return new Intl.DateTimeFormat(language, {
    day: "2-digit",
    month: language === "pt-BR" ? "2-digit" : "short",
    year: "numeric",
    timeZone: "UTC",
  }).format(date)
}

// `value` is a moment: shown as date and hour where the browser is
export function DateTimeText({ value }: { value: string }) {
  const { i18n } = useTranslation()
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return (
    <time dateTime={value} className="tabular-nums">
      {new Intl.DateTimeFormat(i18n.language, {
        day: "2-digit",
        month: i18n.language === "pt-BR" ? "2-digit" : "short",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      }).format(date)}
    </time>
  )
}

export function DateText({ value }: { value?: string | null }) {
  const { t, i18n } = useTranslation()
  if (!value?.trim()) {
    return <span className="text-muted-foreground">{t("notInformed")}</span>
  }
  const text = formatDate(value, i18n.language)
  if (text === value) return text
  return (
    <time dateTime={value} className="whitespace-nowrap tabular-nums">
      {text}
    </time>
  )
}
