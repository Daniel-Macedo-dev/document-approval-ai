import { useTranslation } from "react-i18next"

// `value` is a calendar date, yyyy-mm-dd: read as UTC so the day never shifts
export function DateText({ value }: { value: string }) {
  const { i18n } = useTranslation()
  const format = new Intl.DateTimeFormat(i18n.language, {
    day: "2-digit",
    month: i18n.language === "pt-BR" ? "2-digit" : "short",
    year: "numeric",
    timeZone: "UTC",
  })
  return (
    <time dateTime={value} className="whitespace-nowrap tabular-nums">
      {format.format(new Date(value))}
    </time>
  )
}
