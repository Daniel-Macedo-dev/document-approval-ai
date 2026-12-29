# Explanation of a case

A short text in Portuguese, written by a local model or by code, says why a case needs a person. It passes a guard before it is shown, because an explanation that says something false is worse than none.

The guard is `refusals(text, checks, passages)` in `backend/app/explanation`. It returns one code for each broken rule, each code once, in the order of the table. An empty list means that the text is proved. It denies by default: what it cannot prove, it refuses, and it may refuse ordinary true wording. Nothing shows an explanation yet.

| Code | The text is refused because |
|---|---|
| `empty_text` | it is empty or blank |
| `foreign_number` | a number is not in the findings of the case |
| `foreign_date` | a date is not in the findings, or is not complete |
| `foreign_code` | a code or a CNPJ is not in the findings |
| `false_citation` | it cites a policy, a section or a clause that the case does not have |
| `false_quote` | quoted words are not whole sentences of a passage of the case |
| `approval_statement` | it states or advises an approval, or has a word outside the closed wording |
| `payment_statement` | it states a payment or advises one |
| `link_or_code` | it has a link or program code |
| `not_portuguese` | it is not Portuguese |
| `too_many_sentences` | it has more than four sentences or more than 2000 characters |

A blank text gives `empty_text` alone.

## Where the values come from

From the findings of the checks: their expected, found and difference values, the cited policy passage (code, section and text), the contract (number, clause, page and amendment) and the rule of each check. The `passages` argument adds only the policy codes of its passages: it is not a source of numbers, dates or other codes.

- A number with `R$` or "reais" must be money in the findings (2 or more decimal places, or written as money in a passage).
- A number with `%` or "por cento" must be a percent in the findings.
- The money of the findings is in reais. Another currency is refused as `foreign_number`, wherever it stands: `$` without `R`, `US$`, `U$S`, `USD`, `€`, `EUR`, `£`, `GBP`, `¥`, "euro", "dólar", "libra", "iene" and "yuan".
- Only a value of `difference` may be said without its minus sign.
- A dotted reference such as `2.1` may name a section or a clause of a finding.

## How the text is read

Numbers are read in the Brazilian format (`6.195,00`), also when written in words ("seis mil cento e noventa e cinco", "cinco reais e noventa centavos", "dois e meio por cento"). Dates are `dd/mm/yyyy`, `dd-mm-yyyy`, `dd.mm.yyyy`, `yyyy-mm-dd` or "17 de novembro de 2026". A month, or "dia" with a day ("dia primeiro", "dia 5"), outside a full date is `foreign_date`. Codes are compared without case, separators and leading zeros (`CT-31` is `CT-031`). "dúzia", "dezena", "centena", "milhar", "terço", "dobro", "triplo" and "metade" are never proved.

A sentence ends at `.`, `!`, `?` or `…` before a space or the end, at a blank line, and before or after a list item. Decimals, common abbreviations and the inside of a quote end none. The whole text, with its spaces and quotes, has at most 2000 characters.

## Citations

The passages of the case are the `passages` argument and the passage of each finding. A citation is judged with its whole sentence, however far apart its words are.

- A policy code (`POL-03`) must be the code of a passage of the case.
- A section ("seção 2.1", "item 2.1", "§ 2.1", "seções 2.1 e 3.2") must be the section of a passage. If the sentence names a policy, the section must be of that policy. If it names two or more, its sections are refused. A sentence about a contract may cite a section only when it names the policy.
- A clause ("cláusula 4.1", "cl. 4.1", "cláusula n.º 4.1", "cláusula contratual 4.1", "art. 4.1", "artigo 4.1") must be a clause of a contract of the findings. If the sentence names contracts, every one of them must have it.
- A sentence that names a policy may cite a clause only when it also names a contract by its code and cites a section.
- A dotted number with no word before it, in a sentence that names a policy or a contract, is a citation too.
- An ordinal or Roman clause or section ("cláusula segunda", "cláusula IV") is refused. "A cláusula do contrato" with no number is not a citation.

## Quotes

- Quoted words (`"…"`, `“…”`, `«…»`, `‘…’`, `'…'`, `„…“`, `‹…›`) must be one or more whole sentences of one passage, in a row. Case, accents, spaces and final punctuation do not count. A piece of a sentence is refused.
- The sentence of a quote may cite one section and name one policy at most, and the quote must be from them. With more, its quotes are refused.
- A sentence that speaks of a clause and cites no section proves no quote, because the findings do not hold the text of a clause.
- A double quote mark with no pair and an empty quote are refused.

## Closed wording

When no other rule is broken, every word outside the quotes must be in the closed set of `vocabulary.py`, or the text is `approval_statement`. No word of the set states or advises an outcome. What may be said of the outcome is a short list of whole phrases:

- "precisa de", "exige", "aguarda" or "espera" "revisão", also "por uma pessoa";
- "uma pessoa" or "um aprovador" "precisa", "deve" or "vai decidir";
- "espera" or "aguarda" "uma pessoa", also "a decisão de uma pessoa";
- "não foi aprovado" or "não foi aprovada", only before "e espera", "e aguarda", "e precisa" or "e exige".

Some other words pass only in a fixed place, such as "passa do total", "Vale a POL-03", "no dia" and "antes do permitido". A whole clause of a passage (split at `.`, `:` and `;`) may be said too; if the sentence names a policy, only a clause of that policy. A phrase or a clause is read word by word when "não", "nem", "nenhum", "nenhuma" or "?" stands anywhere outside it in the same sentence; for "um aprovador vai decidir", anywhere in the text.

Some sentences are refused even when their words are listed: "não", "nem", "nenhum", "nenhuma" or "sem" before "diferença", "acima", "maior", "cobra", "soma", or a form of "mudar" followed by "preço", "preços", "total" or "valor"; "não muda" (also with "nem" or "sem") right after "preço", "preços", "total" or "valor", with or without "do" or "da" and one word between ("o total do pedido não muda"), also "nenhum preço muda"; "diferença" with "zero" or `0` in the same sentence; "diferença" followed by "nenhum" or "nenhuma"; "está" or "estão" followed by "com", "no", "na" or "em"; an amount written as `R$ 0` or `R$ 0,00`; and a sentence that ends in "não" or "não há". Quotes and allowed phrases or clauses are not read for this.

## Statements, links and language

- Approval: every word that starts with "aprov" or "autoriz" or "homolog"; "liberar", "liberado", "liberação", "libere"; "deferido", "deferir", "defiro"; "pode seguir", "pode prosseguir". This holds inside a quote too.
- Acceptance, also inside a quote: "aceitar", "aceite", "aceitou", "aceitável", "aceitação"; "pode/deve/precisa ser aceito"; "foi/está/fica/será/seja aceito", in the four forms of "aceito".
- Payment: the forms of "pagar", "quitar" and "liquidar" ("pagando", "pagável"; not "líquido" or "líquida"), words that start with "transfer", "deposit" or "credit", and "pagamento" except in "prazo de/para pagamento", "condição de pagamento", "condições de pagamento" and "forma de pagamento". This holds inside a quote too.
- Link or code: `http`, `://`, `www.`, `mailto:`, `@`, a bare domain (`exemplo.com.br`), a Markdown link, a backtick, `~~~`, a tag, `{` or `}`.
- Language: a common English or Spanish word is refused, and so is a sentence of four or more words with no joining word of Portuguese. A proved quote does not count.

## Known limits

It can pass a false text:

- It checks that a value exists, not what the text says about it. A found price said as the contract price passes, and so do "acima" for "abaixo" and "dias" for "unidades": the direction of a comparison is not checked yet.
- The closed wording cannot stop every false statement built from listed words, for example "O fornecedor tem o valor.".
- A value of a policy may be said of the case: "A diferença é de 2%." passes, because a passage holds that value.
- Each sentence is judged alone, so a later one can deny it: "A nota precisa de revisão. Não é o caso.".
- It does not read every way to write a number: "primeiro" and "segundo" (except "primeiro de" a month), ordinals above "décimo" other than "vigésimo" and "trigésimo", fractions such as "um quarto", "um dia e meio" (read as 1), Roman numerals.
- "um" and "uma" alone are read as articles.
- A currency that is not in the list above, such as "peso" or "franco", is not seen: its value is read as a plain number.
- A clause in a sentence that names no contract may be of any contract of the case.
- A quote is checked against its own sentence only. Words that are quoted truly can still be used to say something false.
- A code of a passage is found as every code is, so "PO-L04" counts as `POL-04`.
- A bare domain with an ending that is not in the list is not seen.
- List items written on one line, and a sentence that ends with an abbreviation ("Ltda."), are not counted apart.

It can refuse a true text:

- A word outside the closed wording, such as the name of a supplier or "o preço passou".
- A denial or a condition: "não pode ser aceito", "ainda não foi paga".
- A true sentence that the rules above catch, such as "A cláusula está no contrato.".
- A quote of a passage that holds a word of approval or payment ("contrato aprovado", "não recebe pedido novo nem pagamento").
- A quote of a part of a sentence, and two sections or two policies in one sentence.
- A passage given only in `passages` can be named by its policy code and quoted. Its section number, and a number or date in its text, are still refused when no finding holds them.
- A number in the English format, a time of day, a partial date, a month named alone, or "marco" as a common word or a name (read as March).
- A currency word used for something else, such as "libra" as a weight.
- A unit glued to a number (`10kg`), which is read as a code.
- Digits and words mixed in one number ("6 mil cento e noventa e cinco").
- A number followed by a space and 3 digits, which is read as one number (`50 000`).
- A clause that is not dotted.
