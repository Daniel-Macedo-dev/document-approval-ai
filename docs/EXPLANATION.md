# Explanation of a case

A short text in Portuguese, written by a local model or by code, says why a case needs a person. It passes a guard before it is shown, because an explanation that says something false is worse than none.

The guard is `refusals(text, checks, passages)` in `backend/app/explanation`. It returns one code for each broken rule, each code once, in the order of the table. An empty list means that the text is proved. It denies by default: what it cannot prove, it refuses. Nothing shows an explanation yet.

| Code | The text is refused because |
|---|---|
| `empty_text` | it is empty or blank |
| `foreign_number` | a number is not in the findings of the case |
| `foreign_date` | a date is not in the findings, or is not complete |
| `foreign_code` | a code or a CNPJ is not in the findings |
| `false_citation` | it cites a policy, a section or a clause that the case does not have |
| `false_quote` | quoted words are not in a passage of the case |
| `approval_statement` | it states an approval or advises one |
| `payment_statement` | it states a payment or advises one |
| `link_or_code` | it has a link or program code |
| `not_portuguese` | it is not Portuguese |
| `too_many_sentences` | it has more than four sentences |

A blank text gives `empty_text` alone.

## Where the values come from

From the findings of the checks: their expected, found and difference values, the cited policy passage (code, section and text), the contract (number, clause, page and amendment) and the rule of each check. The `passages` argument adds only the policy codes of its passages: it is not a source of numbers, dates or other codes.

## Citations and quotes

The passages of the case are the `passages` argument and the passage of each finding. The clauses of the case are the contract clauses of the findings.

- A policy code (`POL-03`) must be the code of a passage of the case.
- A section ("seção 2.1", "item 2.1", "§ 2.1", "seções 2.1 e 3.2", "POL-03 2.1") must be the section of a passage. With a policy code ("POL-03 2.1", "seção 2.1 da POL-03", "POL-03, seção 2.1") both must be of the same passage.
- A clause ("cláusula 4.1", "cláusulas 4.1 e 4.2", "cl. 4.1") must be a clause of a contract. A clause with a policy code is refused.
- An ordinal or Roman clause or section ("cláusula segunda", "cláusula IV") is refused. "A cláusula do contrato" with no number is not a citation.
- Quoted words (`"…"`, `“…”`, `«…»`, `‘…’`, `'…'`, `„…“`, `‹…›`) must be in the text of one passage, on whole words. Case, accents, spaces and final punctuation do not count.
- The sentence of a quote limits where it may come from: the sections that it cites; with no section, the policies that it names. A sentence that speaks of a clause and cites no section proves no quote, because the findings do not hold the text of a clause.
- A double quote mark with no pair and an empty quote are refused.

## Statements, links and language

- Approval: every word that starts with "aprov" or "autoriz" or "homolog"; "liberar", "liberado", "liberação", "libere"; "deferido", "deferir", "defiro"; "pode seguir", "pode prosseguir". This holds inside a quote too.
- Acceptance, also inside a quote: "aceitar", "aceite", "aceitou", "aceitável", "aceitação"; "pode/deve/precisa ser aceito"; "foi/está/fica/será/seja aceito", in the four forms of "aceito". "É aceito", as a policy says it, passes.
- Payment: the forms of "pagar", "quitar" and "liquidar" ("pagando", "pagável"; not "líquido" or "líquida"), and "pagamento" except in "prazo de/para pagamento", "condição de pagamento", "condições de pagamento", "forma de pagamento" and "data de pagamento". This holds inside a quote too.
- Link or code: `http`, `://`, `www.`, `mailto:`, `@`, a bare domain (`exemplo.com.br`), a Markdown link, a backtick, a tag, `{` or `}`.
- Language: a common English or Spanish word is refused, and so is a sentence of four or more words with no common Portuguese word. A proved quote does not count.
- A sentence ends at `.`, `!`, `?` or `…` before a space or the end, at a blank line, and before or after a list item. Decimals, common abbreviations and the inside of a quote end none.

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
- A citation in words that are not listed above is not read: "item 2", "a segunda das cláusulas", "2ª cláusula", "cláusula B", "anexo 4.1". So is a policy named by its title, which is then not paired with the section.
- A quote is checked against its own sentence only. A section cited in the sentence before, or before a blank line, does not limit it. Words that are quoted truly can still be used to say something false.
- Words with no quote marks, or in single quote marks with no pair, are not read as a quote.
- An approval or a payment in other words passes: "está de acordo", "dar baixa", "o valor saiu da conta", "siga em frente", "a empresa aceita a nota", "o título se liquida".
- A code of a passage is found as every code is, so "PO-L04" counts as `POL-04`.
- A foreign word that is not in the list passes in a sentence that also has a Portuguese word, or has less than four words. "for" is not in the list, because it is Portuguese too.
- A bare domain with an ending that is not in the list is not seen.
- List items written on one line, and a sentence that ends with an abbreviation ("Ltda."), are not counted apart.

It can refuse a true text:

- A denial or a condition: "a nota não foi aprovada", "não pode ser aceito", "ainda não foi paga".
- A quote of a passage that holds a word of approval or payment ("contrato aprovado", "não recebe pedido novo nem pagamento").
- "aproveitar" and other words that start like a word of approval.
- A quote that leaves words out with "…", or starts with it.
- A passage given only in `passages` can be named by its policy code and quoted. Its section number, and a number or date in its text, are still refused when no finding holds them: so "POL-04 4.3" is `foreign_number` when no finding has a 4.3.
- A short Portuguese sentence of four words or more with none of the common words.

- A number in the English format, a time of day, a partial date, a month named alone, or "marco" as a common word or a name (read as March).
- A currency word used for something else, such as "libra" as a weight.
- A unit glued to a number (`10kg`), which is read as a code.
- Digits and words mixed in one number ("6 mil cento e noventa e cinco").
- A number followed by a space and 3 digits, which is read as one number (`50 000`).
- A clause that is not dotted.
