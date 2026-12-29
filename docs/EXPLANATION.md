# Explanation of a case

A short text in Portuguese, written by a local model or by code, says why a case needs a person. It passes a guard before it is shown, because an explanation that says something false is worse than none.

The guard is `refusals(text, checks, passages)` in `backend/app/explanation`. It returns one code for each broken rule, each code once, in the order of the table. An empty list means that the text is proved. It denies by default: what it cannot prove, it refuses. Nothing shows an explanation yet.

| Code | The text is refused because |
|---|---|
| `empty_text` | it is empty or blank |
| `foreign_number` | a number is not in the findings of the case |
| `foreign_date` | a date is not in the findings, or is not complete |
| `foreign_code` | a code or a CNPJ is not in the findings |

## Where the values come from

Only from the findings of the checks: their expected, found and difference values, the cited policy passage (code, section and text), the contract (number, clause, page and amendment) and the rule of each check. The `passages` argument is not a source of values.

- A number with `R$` or "reais" must be money in the findings (2 or more decimal places, or written as money in a passage).
- A number with `%` or "por cento" must be a percent in the findings.
- The money of the findings is in reais. Another currency is refused as `foreign_number`, wherever it stands: `$` without `R`, `US$`, `U$S`, `USD`, `€`, `EUR`, `£`, `GBP`, `¥`, "euro", "dólar", "libra", "iene" and "yuan".
- Only a value of `difference` may be said without its minus sign.
- A dotted reference such as `2.1` may name a section or a clause of a finding.

## How the text is read

Numbers are read in the Brazilian format (`6.195,00`), also when written in words ("seis mil cento e noventa e cinco", "cinco reais e noventa centavos", "dois e meio por cento"). Dates are `dd/mm/yyyy`, `dd-mm-yyyy`, `dd.mm.yyyy`, `yyyy-mm-dd` or "17 de novembro de 2026". A month, or "dia" with a day ("dia primeiro", "dia 5"), outside a full date is `foreign_date`. Codes are compared without case, separators and leading zeros (`CT-31` is `CT-031`). "dúzia", "dezena", "centena", "milhar", "terço", "dobro", "triplo" and "metade" are never proved.

## Known limits

It can pass a false text:

- It checks that a value exists, not what the text says about it. A found price said as the contract price passes, and so do "acima" for "abaixo" and "dias" for "unidades".
- It does not read every way to write a number: "primeiro" and "segundo" (except "primeiro de" a month), ordinals above "décimo" other than "vigésimo" and "trigésimo", fractions such as "um quarto", "um dia e meio" (read as 1), Roman numerals.
- "um" and "uma" alone are read as articles.
- A currency that is not in the list above, such as "peso" or "franco", is not seen: its value is read as a plain number.

It can refuse a true text:

- A number in the English format, a time of day, a partial date, a month named alone, or "marco" as a common word or a name (read as March).
- A currency word used for something else, such as "libra" as a weight.
- A unit glued to a number (`10kg`), which is read as a code.
- Digits and words mixed in one number ("6 mil cento e noventa e cinco").
- A number followed by a space and 3 digits, which is read as one number (`50 000`).
- A clause that is not dotted.
