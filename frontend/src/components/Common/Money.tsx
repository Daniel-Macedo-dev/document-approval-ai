import { useTranslation } from "react-i18next"

const reais = new Intl.NumberFormat("pt-BR", {
  style: "currency",
  currency: "BRL",
})

// `value` is the decimal text of the API. Intl reads the text exactly (the cast
// is only for the older type definition), so it never becomes a float. With no
// text there is no amount: Intl would show it as zero.
export function Money({ value }: { value?: string | null }) {
  const { t } = useTranslation()
  return (
    <span className="block whitespace-nowrap text-right tabular-nums">
      {value?.trim() ? (
        reais.format(value as unknown as number)
      ) : (
        <span className="text-muted-foreground">{t("notInformed")}</span>
      )}
    </span>
  )
}
