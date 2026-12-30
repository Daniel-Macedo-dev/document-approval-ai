# Explanation of a case

A short text in Portuguese, written by a local model or by code, says why a case needs a person. It passes a guard before it is shown, because an explanation that says something false is worse than none.

The guard is `refusals(text, checks, passages)` in `backend/app/explanation`. It returns one code for each broken rule, each code once, in the order of the table. An empty list means that the text is proved. It denies by default: what it cannot prove, it refuses, and it may refuse ordinary true wording.

| Code | The text is refused because |
|---|---|
| `empty_text` | it is empty or blank |
| `too_long` | it has more than 2000 characters |
| `foreign_number` | a number is not in the findings of the case, or is not written in an allowed form |
| `foreign_date` | a date is not in the findings, or is not complete |
| `foreign_code` | a code or a CNPJ is not in the findings |
| `false_citation` | it cites a policy, a section or a clause that the case does not have |
| `false_quote` | quoted words are not whole sentences of a passage of the case |
| `approval_statement` | it states or advises an approval, or has a word outside the closed wording |
| `payment_statement` | it states a payment or advises one |
| `link_or_code` | it has a link or program code |
| `not_portuguese` | it is not Portuguese |
| `too_many_sentences` | it has more than four sentences |
| `false_comparison` | a sentence compares in a way that no finding of a failed check says |

A blank text gives `empty_text` alone. A text with more than 2000 characters, counted with its spaces and quotes, gives `too_long` alone, before anything is read.

## What is written now

Code writes the text, and the local model may write it in its place (see below). Every reason of a `fail` or a `cannot_check` has a sentence. The explanation of a case is `null` when every check passes, or when the guard refuses the text of code.

The text is in Portuguese, with 2 to 4 sentences. The one of code takes its amounts, quantities, dates and line numbers from the findings, and it repeats no text of the document, such as a name, an item, a CNPJ, an order number or a contract number. The policy codes and sections are those of the cited passages.

The rest of this section, up to "The model", is about the text of code.

Without K6:

- One policy: a sentence with the facts, then "Vale a POL-02, seção 2.2: uma pessoa precisa decidir." ("seções 2.1 e 2.4" for more than one section).
- Two or three policies: one sentence for each, such as "Pela POL-02, seção 2.2, …; ….", then "Uma pessoa precisa decidir."
- Four policies or more: a sentence each would pass the limit of four, so they are joined in one, "Pela POL-01, seção 2.1, …; pela POL-02, seção 2.2, …; …." followed by "Uma pessoa precisa decidir."

With K6, which compares the charged sum with the maximum:

- When K6 is the only reason: the charged sum, a sentence with the difference from the order total (not for an order of zero) and the rule.
- With other reasons, three sentences: all the other facts by policy ("Pela POL-01, seções 2.1 e 3.1, …; …; pela POL-02, seção 2.2, …."), the charged sum alone, and the rule of K6.

The facts of a policy are joined with "; ", and the same fact is written once. No sentence but the one of the charged sum compares: every other one says that two values differ. When more than one finding has one of these reasons, it is said with no figure and no count: a line that differs, a negative value, a quantity above the limit, a quantity of zero or less, a price above the contract, a contract not valid on the date (which then has no date).

**A sum of K4.** The sum of the quantities is left out, and only the limit is said, when a quantity may not be in it: a line of the document or of a case of the order is not read, a line of the document has a quantity of zero or less, not every page was read, or the document has more items than the limit.

**A partial sum of K6.** K6 adds only the totals that can be read, of this invoice and of the earlier ones, and a `fail` does not say when one was left out. The step `explain` finds that out, from the order and the supplier of the case. The sentence is then "A soma cobrada no pedido é de no mínimo R$ X, acima do máximo de R$ Y." ("…, acima do total do pedido" for an order of zero), the sentence with the difference is left out, and the model is not asked.

**What could not be checked.** With no answer of the ERP, no supplier or no valid order, the fact says what the check could not check: the supplier (K1), the order (K2), the quantity (K4), the price (K5), the total on the order (K6), the duplicate (K7), the due date (K8), or the contract (K8, when it cites POL-03). A case that was handed to a person without its checks says "a conferência não foi feita".

Both reasons of K7, the same file and the same number, have one clause: "outro documento parece ser o mesmo". It names no other case, number, status or date. The stored text and its passages are the same for every reader, so they are made from what a sender who may not see the earlier case is shown:

- With a finding of the same file, no finding that names a case by its number is cited. A finding of a payable stays (section 4.2 of POL-06).
- For an earlier case, the sections that tell its status are replaced: 3.1 by 2.1, and 3.2 by 2.2.

### The model

With `EXPLANATION_BY_MODEL=true` (off by default), the local model (`MODEL_NAME`) is asked to write the text of a case that code has a text for. It is told only what code writes from the findings, one finished sentence a line: each fact, followed by its policy code and sections in square brackets, and, when K6 is the only reason, the sentence with the difference, which has no brackets. No field of the document is sent as it was read: no name, item, order number, CNPJ or case number.

The model is asked to copy every fact sentence, in order and without the brackets, and to end with one sentence of the rule, with the policy and sections of the last fact that has them. So, unlike the text of code, its text names one policy only. With four facts or more that makes more than four sentences, so the guard refuses the text and the one of code is shown.

The model's text is shown, with `source` `model` and the passages of the text of code, only when the guard proves it against the findings of the checks that did not pass, which are the ones the model is told of. In every other case the text of code is shown:

- the guard refuses it: the call's status is `refused by the guard:` with the codes, and the refused text is neither stored nor logged;
- the model server is off, or the connection is lost;
- the answer is cut, does not match its schema, or the model did not get the whole prompt;
- the call takes more than 120 seconds;
- with `MODEL_MODE=recorded`, there is no recorded answer.

With a partial sum of K6 the model is not asked.

Each text that is stored has the call that made it in `model_call`, with the step `explanation`. A call whose text is not stored, because the case was decided, the results changed or another worker stored first, leaves no row. The command that records the answers is in [DATA.md](DATA.md).

### Storing

The step `explain` stores the text in `run.explanation`, after the checks and the route are committed. It makes the text with no lock on the case and no open transaction, so a slow model holds up no decision. It then locks the case and stores the text only if the case still waits, has no text yet, has the same findings and the sum of K6 is still partial or still whole; otherwise the text is made again. The screen reads the findings and the text in one statement, so it never shows the text of older findings. The text is not part of the fingerprint of what a person saw, so a text that arrives late refuses no decision. When a result or a finding of the checks of the run changes, the stored text is dropped (SQL `NULL`: not asked for these results). The step then runs again, as it does when the job of a case was lost after the checks: the recovery job, which runs every 10 seconds, queues it. When nothing can be said, the step stores `{}`, the case shows `null`, and it is not asked again. A step that fails on every attempt also ends with `{}`.

The guard refuses "R$ 0,00" and a percent of 0,00%, so a zero amount and a percent that rounds to zero are left out. A total of zero is said as "o total da nota é nulo".

## Where the values come from

From the findings of the checks: their expected, found and difference values, the cited policy passage (code, section and text), the contract (number, clause, page and amendment) and the rule of each check. The `passages` argument adds only the policy codes of its passages: it is not a source of numbers, dates or other codes.

The key of a value of a finding gives its kind, never its decimals (the last part of a dotted key counts):

- money: `unit_price`, `line_total`, `total`, `amount`, `order_total`, `maximum`, `charged`, `freight`, `other_charges`, `taxes`, `discount`;
- percent: `percent`;
- `clause`: no number at all. It is a reference only;
- every other key: a plain number.

The numbers and dates in the text of a passage, and in a text value of a finding, are read by the same rules as those of an explanation. The marks, and the joining of letters and digits into one code, apply to the explanation only. A number written there in parts proves none of its digits: groups of 3 digits apart by a space (`50 000`), a scale word after it ("2 mil", "5,9 milhões", "mi", "bi"), "vírgula", "e meio" or "centavos".

- A number with `R$` or "reais" must be money in the findings.
- A number with `%` or "por cento" must be a percent in the findings.
- The money of the findings is in reais. Another currency is refused as `foreign_number`, wherever it stands: `$` without `R`, `US$`, `U$S`, `USD`, `€`, `EUR`, `£`, `GBP`, `¥`, "euro", "dólar", "libra", "iene" and "yuan".
- Only a value of `difference` may be said without its minus sign.
- A dotted reference such as `2.1` may name a section or a clause of a finding.

## How the text is read

Accents, case, hidden characters and repeated spaces do not count. The lists below are closed: what is not in them is refused.

### Numbers

The only forms of a number:

- digits in the Brazilian format (`50`, `6.195,00`);
- money, with `R$` before or "real" or "reais" after;
- percent, with `%` or "por cento" after ("por cento" counts only directly after a digit);
- one minus sign directly before (`-10`, `-R$ 10,00`, `R$ -10,00`).

Outside a full date, a number written in words is `foreign_number`; it is not calculated. Refused words are the cardinals (zero to "novecentas", "cem", "cento", "mil", "milhão", "bilhão", "trilhão", "hum"), the ordinals ("primeiro" to "décimo", "undécimo", "duodécimo", the tens from "vigésimo", "centésimo", "milésimo", "milionésimo"), "meio" and "meia", and "dúzia", "dezena", "centena", "milhar", "terço", "dobro", "triplo", "quádruplo", "quíntuplo", "vintena" and "metade".

Only these pass:

- "um" or "uma" before a word, unless the word is a unit of time (dia, semana, quinzena, mês, bimestre, trimestre, quadrimestre, semestre, ano, biênio, década, século, milênio, hora, minuto, segundo), "real", "reais", "centavo", "unidade", "vírgula", "e meio" or "e meia";
- "segundo o" and "segundo a";
- "em primeiro lugar";
- a weekday with a hyphen, such as "sexta-feira".

These are `foreign_number` too:

- a plain number followed by a word that is not in the closed wording (`50 BRL`, `118 k`, `118 x 2`, "50 pontos percentuais");
- `p.p.` or `pp`; `R$` after a number; "50 de reais"; `%` before a number;
- `brl`, `rs`, `x`, `k`, "menos" or "menos de" before a number or before `R$`;
- a dash with a space between it and the number or `R$` that follows (`R$ - 50`, `- R$ 50`), a long dash glued before a number or `R$`, and two minus signs;
- one of `+ = < > ~ ^ * × ÷ ± ≈ ≤ ≥ ‰ ‱ # ° |` next to a number;
- two numbers with only spaces, commas, "ponto", "vírgula" or "e" between them (`118 119`, `50 e 60`, `50 000`), unless both are dotted references, or one is a date or a CNPJ;
- a letter of an alphabet that is not Latin, anywhere in the text.

These marks are judged in the text of the explanation only, not in the values and passages of the findings.

Two things are dropped before the text is read: paired `**` around words, and `/unidade` directly after a number.

### Dates

A date is `dd/mm/yyyy`, `dd-mm-yyyy`, `dd.mm.yyyy`, `yyyy-mm-dd` or a day, "de", a month, "de" and a year, such as "17 de novembro de 2026". The day may be digits, "primeiro" or number words, and the year 4 digits or number words. Number words are calculated only inside such a date, and words that do not add up to one number are refused.

Outside a full date these are `foreign_date`: a month, a short month (jan, fev, mar, abr, mai, jun, jul, ago, set, out, nov; "dez" only after a day) and "dia" with a day ("dia um", "dia primeiro", "dia 5").

### Codes

Codes are compared without case, separators and leading zeros (`CT-31` is `CT-031`). Letters and digits with spaces or dashes between them are one code:

- 1 to 4 letters before a number, unless they are a word of the closed wording, a month, a number word or a mark or currency: `PO 50` is the code PO50 and `CT 031` is `CT-031`. A `p` or an `n` with no dot is a code too (`p 50`); `p. 2` and `n. 2` are not;
- the same letters after a code (`P-204 B`), and a single "a", "e" or "o" after a code when punctuation or the end follows.

### Sentences

A sentence ends at `.`, `!`, `?` or `…` before a space or the end, at a blank line, and before or after a list item. Decimals, common abbreviations and the inside of a quote end none.

## Citations

The passages of the case are the `passages` argument and the passage of each finding. A citation is judged with its whole sentence, however far apart its words are.

- A policy code (`POL-03`) must be the code of a passage of the case. Only a hyphen, a space or nothing may stand between "POL" and its number: "POL/03", "POL.03" or "POL – 03" is refused.
- After a cited section or clause, "do", "da", "dos" or "das" names its owner, also past a list, a page or "é". A section or item belongs only to a policy named by its code ("da POL-03", "da política de tolerância POL-07"). A clause belongs only to a contract or its amendment ("do contrato", "do CT-031", "do aditivo"). Any other owner, first or second, is refused.
- A section ("seção 2.1", "item 2.1", "§ 2.1", "seções 2.1 e 3.2") must be the section of a passage. If the sentence names a policy, the section must be of that policy. If it names two or more, its sections are refused, with one exception: a sentence that starts with "Pela POL-01," is read in parts, divided at each "; pela POL-02,", and each part cites for its own policy. A sentence about a contract may cite a section only when it names the policy.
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

Some words that could say what happened to a case pass only about their subject:

- "fornecedor do documento está inativo";
- "pedido citado no documento está encerrado", "… está cancelado" or "… é inexistente no ERP";
- "total da nota é nulo" or "total da nota é negativo";
- "valor negativo" or "valores negativos";
- "outro documento parece ser o mesmo". "parece" and "mesmo" are not words of the set on their own.

The other facts of the text of code that need a word outside the set pass as whole phrases too:

- "soma das quantidades", "quantidade é nula ou negativa";
- "está fora da vigência do contrato", "as datas de início e fim da vigência estão invertidas";
- "há um preço unitário nulo ou negativo", "prazo de pagamento é negativo";
- "há um dado incerto", "falta um dado para a conferência", "falta o total de outra nota do pedido";
- "a leitura do documento falhou", "há contratos com dados que diferem", "o documento cita vários vencimentos", "o documento tem itens demais para a leitura completa", "falta o contrato que o aditivo cita";
- "soma cobrada no pedido é de no mínimo", only before `R$`.

Some facts of the text of code hold "não" or "sem", which would have every phrase of the sentence read word by word. These are taken out first, and only as a whole clause: at the start of the sentence or after ";" or ",", and ending at ";" or at the end.

- "sem resposta do ERP, não foi possível conferir o fornecedor", and the same with "sem fornecedor identificado" or "sem um pedido válido", and with "o pedido", "a quantidade", "o preço", "o total no pedido", "a duplicidade", "o vencimento" or "o contrato";
- "a conferência não foi feita", "o pedido não tem um item do documento";
- "não há registro de entrega de um item", "não há preço de contrato para um item";
- "há páginas que não foram lidas", "o fornecedor do documento está sem cadastro no ERP".

Some other words pass only in a fixed place, such as "passa do total", "Vale a POL-03", "no dia", "antes do permitido" and "em primeiro lugar". A whole clause of a passage (split at `.`, `:` and `;`) may be said too; if the sentence names a policy, only a clause of that policy. A phrase or a clause is read word by word when "não", "nem", "nenhum", "nenhuma" or "?" stands anywhere outside it in the same sentence; for "um aprovador vai decidir", anywhere in the text.

Some sentences are refused even when their words are listed: "não", "nem", "nenhum", "nenhuma" or "sem" before "diferença", "acima", "maior", "cobra", "soma", or a form of "mudar" followed by "preço", "preços", "total" or "valor"; "não muda" (also with "nem" or "sem") right after "preço", "preços", "total" or "valor", with or without "do" or "da" and one word between ("o total do pedido não muda"), also "nenhum preço muda"; "diferença" with `0` in the same sentence; "diferença" followed by "nenhum" or "nenhuma"; "está" or "estão" followed by "com", "no", "na" or "em"; an amount written as `R$ 0` or `R$ 0,00`; and a sentence that ends in "não" or "não há". Quotes and allowed phrases or clauses are not read for this.

## Comparisons

Judged only when no other rule is broken, sentence by sentence, outside the quotes and the passage clauses. A sentence compares when it has a word such as "abaixo", "acima", "antes", "depois", "maior", "menor", "mais", "até", "sob", "entre", "como", "passa" or a form of "mudar", or says "the same as" ("é o do contrato", "tem o prazo do contrato", "no prazo"). It is accepted only in the direction of a finding of this case whose check result is `fail`:

| Reason of the finding | What may be said |
|---|---|
| `price_above_contract` | the price is above the contract price |
| `quantity_above_allowed` | the quantity is above the order or the limit; "the order" only when the sum is above the ordered quantity |
| `total_above_tolerance` | the total is above the order or the maximum |
| `due_too_early` | the due date is before the allowed one, the term is shorter than the contract's, or the correct due date is the expected one |
| `line_total_differs` | the total of the item is above or below, as the found and expected values say |
| `total_differs` | the total is above or below the sum, as the found and expected values say |

No other reason has a comparison, and "depois", "até", "the same as" and changes are never accepted. The whole sentence must match one closed shape (`SHAPES` in `vocabulary.py`): an optional "se" or "por isso,", the subject, the direction, what it is compared with and an optional end about the person who decides. A value or code of the subject must be a found value of that finding, the amount after the verb and before the direction a difference value, and one after the direction an expected value (not a page, a line or what was already counted). A number of days is only such an amount. The charged sum of K6, and no other subject, may be said "é de no mínimo". A shape that does not match is refused, so "a diferença" as the subject, superlatives and two comparisons in one sentence are.

## Statements, links and language

- Approval: every word that starts with "aprov" or "autoriz" or "homolog"; "liberar", "liberado", "liberação", "libere"; "deferido", "deferir", "defiro"; "pode seguir", "pode prosseguir". This holds inside a quote too.
- Half a sentence: "foi" or "foram" (also with "também") that ends its clause, before punctuation, "e", "mas", "ou" or the end, states an outcome that it does not name.
- Acceptance, also inside a quote: "aceitar", "aceite", "aceitou", "aceitável", "aceitação"; "pode/deve/precisa ser aceito"; "foi/está/fica/será/seja aceito", in the four forms of "aceito".
- Payment: the forms of "pagar", "quitar" and "liquidar" ("pagando", "pagável"; not "líquido" or "líquida"), words that start with "transfer", "deposit" or "credit", and "pagamento" except in "prazo de/para pagamento", "condição de pagamento", "condições de pagamento" and "forma de pagamento". This holds inside a quote too.
- Payment told without those words: "condição", "condições" or "forma de pagamento" with a date in the same sentence; and a value ("valor", "total", "soma", "reais" or `R$`) that goes to or is with the supplier, the company or the recipient ("foi ao fornecedor"), or that stands with one of them and "tem" or "há". Each part between ";" is read alone.
- Link or code: `http`, `://`, `www.`, `mailto:`, `@`, a bare domain (`exemplo.com.br`), a Markdown link, a backtick, `~~~`, a tag, `{` or `}`.
- Language: a common English or Spanish word is refused, and so is a sentence of four or more words with no joining word of Portuguese. A proved quote does not count.

## Known limits

It can pass a false text:

- Outside a comparison it checks that a value exists, not what the text says about it. A found price said as the contract price passes, and so does "dias" for "unidades".
- A comparison is checked for its direction and for the place of each value, not for which value of that place it is: the found quantity said as the price passes ("O preço, 50, passa do contratado."), and so does a quantity of one invoice said to pass the order when only the sum with earlier invoices does.
- The closed wording cannot stop every false statement built from listed words, for example "O fornecedor tem cadastro no ERP." when it has none.
- An owner of a section or clause said without "do" or "da" after the number ("No pedido, a seção 2.1 …") is not seen.
- A value that moves is seen only with the words above: one named in another way, or said to go elsewhere, passes.
- The phrase about another document passes in a case with no duplicate.
- A value of a policy may be said of the case: "A diferença é de 2%." passes, because a passage holds that value.
- Each sentence is judged alone, so a later one can deny it: "A nota precisa de revisão. Não é o caso.".
- "um" and "uma" before a word that is not listed above are read as articles.
- It does not read Roman numerals, or a fraction or multiple word that is not listed above.
- A currency that is not in the list above, such as "peso" or "franco", is seen only when its name follows a number.
- A clause in a sentence that names no contract may be of any contract of the case.
- A quote is checked against its own sentence only. Words that are quoted truly can still be used to say something false.
- A code of a passage is found as every code is, so "PO-L04" counts as `POL-04`.
- A bare domain with an ending that is not in the list is not seen.
- List items written on one line, and a sentence that ends with an abbreviation ("Ltda."), are not counted apart.

It can refuse a true text:

- A word outside the closed wording, such as the name of a supplier or "o preço passou".
- A difference in money with no "é" or "está" before it and no "a" after it, which is read as the value of the subject ("A nota cobra R$ 295,00 acima do pedido.").
- A comparison that matches no shape, such as one with the number of the order after "pedido", and a sentence that the list of comparing words catches without comparing ("são do contrato", "do contrato e do item", where "e" and "é" read alike).
- A denial or a condition: "não pode ser aceito", "ainda não foi paga".
- "foi" or "foram" before a comma or a quote, even when the sentence goes on.
- A value in a sentence that also says "para o fornecedor" or the like, or that has the supplier or the company with "tem" or "há".
- A form of payment beside any date, and a second "do" or "da" that belongs to the contract ("do contrato CT-031 do fornecedor").
- A true sentence that the rules above catch, such as "A cláusula está no contrato.".
- A quote of a passage that holds a word of approval or payment ("contrato aprovado", "não recebe pedido novo nem pagamento").
- A quote of a part of a sentence, and two sections or two policies in one sentence.
- A passage given only in `passages` can be named by its policy code and quoted. Its section number, and a number or date in its text, are still refused when no finding holds them.
- An amount in words ("cinco reais"), "um mês", "uma semana", "por meio de" and "o primeiro dia".
- A quote or a clause of a passage that holds a number word.
- A year in words followed by "e um" or "e uma", which is read as part of the year.
- A dash used as punctuation before a number, as in a list item that starts with a number.
- A word that is not listed right after a number.
- A clause that is not dotted, cited as a number.
- "n° 4", because of the `°` next to a number.
- "Em primeiro lugar" in a sentence that also has "não", "nem", "nenhum", "nenhuma" or "?".
- A number in the English format, a time of day, a partial date, a month named alone, or "marco", "mar", "set" or "out" as a common word or a name (read as a month).
- A currency word used for something else, such as "libra" as a weight.
- A unit glued to a number (`10kg`), which is read as a code.
