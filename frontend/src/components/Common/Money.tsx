const reais = new Intl.NumberFormat("pt-BR", {
  style: "currency",
  currency: "BRL",
})

// `value` is the decimal text of the API. Intl reads the text exactly (the cast
// is only for the older type definition), so it never becomes a float.
export function Money({ value }: { value: string }) {
  return (
    <span className="block whitespace-nowrap text-right tabular-nums">
      {reais.format(value as unknown as number)}
    </span>
  )
}
