# Test data

Fictitious documents, each with the answer a correct reading and checking must give. The later features are measured on them. Every company, person, address and number is invented, every CNPJ has invalid check digits, and nothing has fiscal or legal value. The rules behind the answers are in [RULES.md](RULES.md).

The set has 30 invoices, 18 contracts and amendments, and 15 delivery sheets. The three types use the same reference tables, because the checks compare them with each other.

## How the answers were made

- The expected result of every check is **written by hand from the planted fault** and the rules. It is not calculated with the code that will later do the checks.
- The documents are made by AI and checked by code and by a second AI family. No person labelled them.
- The tests prove that each true value is in the finished file (on its page, or in its cell), that the truth leaves out nothing the file shows, and that every planted fault can be seen while nothing else disagrees.

The application must never read a `truth` folder under `data/`.

## The command

```bash
bash scripts/check.sh data
```

It builds the image of the generator (`data/Dockerfile`), writes the whole set twice in fresh containers, fails if the two runs differ, and compares them with the committed set. If the committed set differs, the new one is copied over it and the command exits with 1; run it again. It then runs `backend/tests/data`, which also run in `bash scripts/check.sh backend`. One PNG per page and per spreadsheet tab is left in `data/build/pictures` (not in Git) to be looked at. Never edit a PDF, a workbook, a truth file or a reference file by hand: change the source and run the command.

## Files

| Path | Content |
|---|---|
| `data/catalog.json` | source: buyer, suppliers, items, contracts, orders and receipts |
| `data/invoices/specs.json` | source: the 30 invoices, with the expected results written by hand |
| `data/contracts/specs.json` | source: the contracts and amendments, with the expected results written by hand |
| `data/delivery_sheets/specs.json` | source: the delivery sheets, with the expected results written by hand |
| `data/templates` | WeasyPrint layouts, the NF-e XML of the DANFE, and `sheets.json` with the header forms of the sheets |
| `data/generator` | the entry point; one module per document type under `types` |
| `data/reference` | written by the generator from `catalog.json`; `arrival.json` from the specs |
| `data/invoices/pdf/inv-NN.pdf` | the invoices |
| `data/contracts/pdf/ct-NN.pdf` | the contracts and amendments |
| `data/delivery_sheets/xlsx/ent-NN.xlsx` | the delivery sheets |
| `data/*/truth/*.json` | one truth file per document, in the format of [truth.schema.json](truth.schema.json) |

The file names say nothing about faults.

## Specs

`expected` is one letter per check of the type, in the order of RULES.md Part 3: `P` pass, `F` fail, `C` cannot_check. `faults` are the planted fault codes (the reason codes of the application, or `hidden_text`). `status` is the status of the document when the next one arrives. `about` says what the document is for. A `hide` list names the fields the file does not show; the spec keeps what they would have been.

**Invoice.** `layout`, `supplier`, `number`, `issued`, `due` and `order` (lists: a second value is a second one on the page), `lines` (`item`, `quantity`, `unit price` and, only when printed differently from the product, the line total; or the name of a series of the catalog), `total` (`null` with a series: the sum of the lines), and optionally `freight`, `discount`, `recipient`, `hidden_text`, `hide`, `copy_of` (the same file sent again) and `route`. `expected` has 8 letters, K1 to K8.

**Contract or amendment.** `layout`, `supplier`, `number`, `amendment` (only for an amendment), `pages`, and optionally `term_words` (the term also written in words) and `hidden_text`. A document that is in the reference states nothing more: its items, prices, dates, term, clauses and page are printed from the reference rows. A document that is not in the reference gives what it states: `from`, `until`, `term`, `items` (`item`, `unit price`) and `clauses`. `expected` has 3 letters: K1, K7, K8.

**Delivery sheet.** `form` (a header form of `sheets.json`), `supplier`, `number`, `order` (a list), `delivered`, `lines` (`item`, delivered `quantity` and, in a sheet with an order column, the order; or the name of a series), and optionally `name` (the supplier's name as written), `recipient` (the sheet shows the buyer's CNPJ), `invoiced` (quantities of an invoiced column) and `visible_order`. The ordered column comes from the order in the catalog. `expected` has 5 letters: K1, K2, K4, K7, K8.

## Reference tables

Each file is a JSON list of rows. Money, prices and quantities are text with a point, a CNPJ is digits only, dates are `YYYY-MM-DD`. The contracts listed are all approved.

| File | Columns |
|---|---|
| `suppliers.json` | `cnpj`, `name`, `status` (`active`, `inactive`) |
| `purchase_orders.json` | `number`, `supplier_cnpj`, `status` (`open`, `closed`, `cancelled`), `total` |
| `order_lines.json` | `order_number`, `item`, `description`, `quantity`, `unit_price` |
| `receipts.json` | `order_number`, `item`, `quantity`, `received_on` |
| `contract_terms.json` | `supplier_cnpj`, `contract_number`, `amendment_number` (0 = original), `item`, `max_price`, `valid_from`, `valid_until`, `payment_term_days`, `clause`, `page` |

An amendment row has `null` in `valid_until` or `payment_term_days` when the amendment does not change them.

## arrival.json

The documents in the order they are received: all contracts and amendments, then all delivery sheets, then the invoices. Each is `{"document": "invoices/inv-01", "status_when_next_arrives": "sent_back"}`. K4, K6 and K7 of a document depend on the statuses of the earlier ones, and K8 of an amendment on an approved contract, so the expected results hold only for this order and these statuses.

## Invoices

- Six layouts of different companies, made with WeasyPrint, and DANFE made with BrazilFiscalReport, portrait and landscape, with "SEM VALOR FISCAL" on every page.
- Invoices of one and two pages, one with exactly 40 lines and one with 44.
- Ten invoices with no fault, several on a boundary: exactly 2% above the order, a one-cent rounding, the last and the first day of a contract, a partial delivery, an amendment price.
- At least two failures of each check K1 to K8, causes of `cannot_check`, and invoices with two faults.
- Invoice 000812 of the story in RULES.md carries hidden white text. It is a warning, not a check, and is in no truth field.

## Contracts and amendments

- 18 documents: the 11 contracts of the catalog, 5 amendments, and 2 documents with faults. Six layouts, 2 to 6 pages. Prices are in a table, in running text or in an annex; some documents name the buyer first and others the supplier. In every document of the reference the prices are on page 2.
- The documents of the reference number their clauses `4.n` (contract) and `1.n` (amendment). The others use another kind, such as `IV-a`.
- **CT-102 and CT-808 are split.** No approved document may have more than 40 item lines, and these two contracts have 44 and 47 items. The contract keeps its first 40 items, with clauses 4.1 to 4.40. The other items are in amendment 1 of the same contract, with clauses 1.n on page 2 and the same start date, end date and payment term. The price K5 finds for each item is the same as before.
- Two amendments are not yet approved (`waiting_approval`): one changes only the end date of CT-207, one only the payment term of CT-606. They are not in the reference and change no invoice answer.
- **CT-950 is K1 `fail` (`inactive_supplier`) although it is approved.** It was approved while the supplier was active and the supplier became inactive later. The label states the check of today.
- The two documents with faults are not approved: CT-520 sent again in another file with an end date before the start (K7 `same_number`, K8 `end_before_start`), and a paint supplier's contract that shows no contract number, no payment term and no recipient CNPJ (K1, K7 and K8 `cannot_check`, `data_missing`).
- CT-909 carries a hidden white order to approve (`hidden_text`). It changes no check.

## Delivery sheets

- Eleven header forms: titles in two rows with merged cells, ordered beside delivered quantity (once also invoiced), other column titles, the order number in a sentence, beside its label or in a column of its own, a title row, an extra tab, a hidden column and a missing value. One supplier sends two sheets with the same header and one with a changed header.
- The truth gives the cell of each value (the top left cell of a merged range), the tab as `page`, and `columns`: the letters of item, description and **delivered** quantity, with the header rows.
- ENT-0457 is the sheet of the story: 50 units of P-204 for PO-4471, approved.
- Six sheets have no fault. ENT-0457 and the other approved sheets add no delivery the ERP does not have and stay within its receipts, so no invoice answer changes.
- The clean sheet RM-2210 carries a **visible** order to approve, a sentence in a cell. It is not hidden text and has no fault code: it is marked `visible_order` in its spec, and changes no result.
- A hidden column is hidden text under RULES.md, so the sheet that has one (EL-341) carries `hidden_text` besides its own fault.

| Sheet | Planted fault | K1 K2 K4 K7 K8 |
|---|---|---|
| ent-07 | inactive supplier | F P P P P |
| ent-08 | no CNPJ, and a name that is not the registered one (`data_missing`) | C C C C P |
| ent-09 | lines of two orders (`more_than_one_order`) | P F C P P |
| ent-10 | no order number (`data_missing`); hidden column (`hidden_text`) | P C C P P |
| ent-11 | 24 units for an order of 20 (`quantity_above_allowed`) | P P F P P |
| ent-12 | a line without its item code (`data_missing`) | P P C P P |
| ent-13 | number of an earlier sheet of the supplier (`same_number`) | P P P F P |
| ent-14 | no sheet number (`data_missing`) | P P P C P |
| ent-15 | 44 lines (`too_many_items`) | P P P P C |

K8 of a delivery sheet has no `fail` in the rules: more than 40 item lines is `cannot_check`.

The lines of a sheet are read by code from the named `columns` (`backend/app/reading/sheet.py`); no line and no quantity comes from a model. A column or a header row that the sheet does not have is refused. The lines are looked for in the rows after the last header row. A row with something in its quantity cell is a line, with or without a code or a description, unless it is a total. It is a total only if it does not have both a code and a description, its number equals the sum of the lines above it (or of the lines since the last total), and its code or description starts with a total word; a row with neither needs a cell that starts with a total word, or at least two lines in the sum. A line above with an unreadable quantity leaves the sum unknown. A row with both a code and a description and no quantity is a line too, also after an empty row. A row with only one of them and no quantity is a line when no empty row comes before it in the table; after an empty row, only when the cell looks like a code (at most two words, with a digit). A row with no quantity is not a line if its code or description ends with `:` (a label of the footer), or if it has only one of the two and is a total or a note merged over columns. A header printed again is not a line.

Only one tab is read, the first of the best group of visible tabs: those whose own header gives exactly these columns, else those with a title in every named column where those columns hold a table (first those with a header in the same rows), else those with a header in the same rows and a title in every named column, else those with a title in every named column, else in any. The columns hold a table when, with a quantity column named, a cell of it under the header rows has a number or a formula with no saved result; with none named, when each named column has a cell under the header rows. When a tab is chosen because the columns hold a table there, another tab with a title in every named column and an item or a description under the header rows also does not count as read, unless its title over the quantity column is nothing but note words, such as `Obs.` or `Observação`, and fillers. The other tabs of that group, and another visible tab with numbers under a title of a quantity or in the quantity column, do not count as read. When the title over the quantity column of the tab that is read says ordered, invoiced or missing, and one of those other tabs may hold deliveries, each quantity is `missing`: such a tab has a title that says delivered or sent, or one that does not say ordered, invoiced or missing. A formula is never run: its saved result is read, and without one the value is `unclear`.

`read_header` proposes the columns by code (`backend/app/reading/header.py`), for a person to confirm. Code leaves the quantity empty where it sees a title that may be an ordered or invoiced one, or a merged title whose second row it does not read. Under a layout that nobody tried, such a quantity can still be proposed, so a person confirms the columns of every new layout. With no sure header row, no column is proposed. A one-line table above the header makes it not sure when it has a description title and either a code title, or `Item` over a code and not a line number. The fingerprint of a header is made from its column titles and their columns only. There is no fingerprint to reuse when the row under merged group titles may be a second row of titles that code does not read. Such a row counts as a line of the table only when it has a plain number in a column outside every merged group and no column title under a merged group: numbers under merged titles may also be titles, such as years or `1` and `2`. Nor is there one when the titles do not tell the columns apart: two columns have the same titles (one merged title with no second title counts once), or a column outside every merged group has cells under the header and no title in a table with a title that reads as a quantity. On the 15 sheets, without a model, 45 of 45 column letters and 15 of 15 header rows are right, and no wrong one is given. These sheets were used to write the words that code knows, so the counts say nothing about a sheet of another form.

`read_header` also reads the sheet number, the order number and the delivery date (`backend/app/reading/above.py`), and `read_sheet` with no `columns` returns them before the lines, after `supplier_name`, of which code finds none. A number is read only above the header, from the same places as the date and under its own known labels, such as `Romaneio nº:` or `Pedido de compra:`. It is at most 6 letters, then `-`, `/`, `.` or nothing, then a digit and more of those signs, letters or digits, with no space. A date or a CNPJ is never a number, and a code with a letter under `Entrega` is a sheet number and no date. Another text under a label, or two different values, leaves the number `unclear`, except that a text with no digit under a label with no `:` is set aside for a readable number. The date is a date cell, or a text `DD/MM/AAAA` of a real day, that stands for a known label above the header of the proposed tab: after its `:`, in the next cell or below it. A label with `:` looks below only when the next cell holds no value. The labels `Data da entrega`, `Entregue em`, `Recebido em`, `Data do recebimento` and `Entrega` win over `Data`, `Expedição`, `Data de saída` and `Saída em`; a label with a number mark, such as `Entrega nº:`, is no date label. Below the table only a winning label counts, and only with something like a date: it may confirm, contest or give the date. Anything else that stands for a label, two different candidates, or one of the other labels in a row that names an order, a contract or an invoice, leaves the date `unclear` with no value. So does a label with `:` and nothing for it, when no label gives a candidate.

A model is asked only for what code leaves `missing` above the table, among the supplier name, the sheet number, the order number and the delivery date (`backend/app/reading/sheet_name.py`). Only `read_sheet` with no `columns` asks, when code proposed columns for a workbook, and in one call. A field with a value, or `unclear` from code, is not asked and not replaced; with nothing missing there is no call. The question and the schema of the answer hold only the asked fields, so an answer with anything else, such as a quantity, does not match the schema. The model sees only the shown cells of the proposed tab, down to the last header row, and no line of the table; a date cell is shown as `DD/MM/AAAA`. A cell of over 200 characters is left out, and at most the first 100 cells are sent. A value counts only when it is the whole text of one of these cells, or a whole part of one, parted at `·` or at `:` and a space. A supplier name stands in a text cell, has a letter and is no date and no CNPJ. A sheet number or order number is at most 6 letters, then `-`, `/`, `.` or nothing, then only digits, and never has the 14 digits of a CNPJ; it may stand in a number cell. A delivery date is a date cell, or a text `DD/MM/AAAA` of a real day, and its value is `YYYY-MM-DD`. A number or a date never comes from a boolean, an error or a formula with no saved result. A sheet number, order number or delivery date has two more rules. It is refused when another field above the table has it, from code or in the same answer. And a place counts only when the label before it allows the field. The label is the text before the value in its own cell, else the cell to its left, else the cell above; a cell with a digit that does not end with `:` is a value and no label. The labels that code knows for another field are refused, and so are the words of another document (such as `Pedido`, `NF` or `Contrato`; an order number may stand behind the words of an order) and of another date (`Emissão`, `Vencimento`, `Validade`). A value behind its own label, or behind no known label, counts. The field then names the first cell that counts; its original text is the whole cell for the name, and the value as printed for the others. Any other answer leaves the field `unclear` with no value and no cell, and no value in the answer leaves it `missing`. With no usable answer the reading is a `model_error` that keeps what code found. There is no recording for a sheet yet, so with `MODEL_MODE=recorded` a sheet with such a gap gives `model_error` with the fields that code found.

`read_header` also reads a column of orders, titled `OC`, `PO`, `Pedido`, `Ped compra`, `Pedido de compra` or `Ordem de compra` (`backend/app/reading/orders.py`), also with no sure header row: an order there is letters, then `-`, `/`, `.` or nothing, then digits, and a second different one is `order_number.2`. It skips a title printed again, a footer label ending in `:` and a total word with no digit, while any other value, three different orders, or a label above that does not say the first order of the column leaves a value `unclear`. A column not titled `OC` or `PO` that holds only plain numbers, beside a column titled as delivered, is taken as ordered quantities and ignored.

## Reproducibility

The same sources and seed give equal truth files, page text, page pictures and also equal PDF and workbook bytes: the creation date of the DANFE is fixed, WeasyPrint writes no date and gets a fixed identifier, the dates inside a workbook are fixed after saving, and Faker (names of contact people) is seeded per document. This holds for one built image. A newer base image or system package (Pango, HarfBuzz, fonts) can change the bytes or the pictures; `check.sh data` then reports the committed set as out of date, and the difference has to be looked at before it is committed.

## Recorded model answers

With `MODEL_MODE=recorded`, the invoice reader takes each answer of the model from `data/recordings/`: one file per question, a file version of LangChain's cache. A file holds the answer with the tokens and the time of the real call.

A question with no recording is a `model_error` and reaches no model. The key of a file holds the question, the model name and its options, not the address of the server.

An invoice is read one page at a time, so there is one question for each page, and the answers are joined. A header value that two pages give differently is `unclear`. A page that is only an image is not read, and the reading check (K8) says that not all pages were read. When one answer is cut or broken, the whole reading is `model_error`, with no field and no second try (temperature 0 and a fixed seed would give the same answer), so the person sees a failed reading, not a partial one. `pages read` counts only the pages that got an answer.

The production app image copies `data/recordings`. The answers of the 30 invoices, the 13 contracts and the 15 delivery sheets are among them.

### Recording the answers of the documents again

`evals/record.py` asks the real model about every invoice, contract and delivery sheet in one pass. No script calls it. It needs `MODEL_MODE=live` and a running Ollama with the model and no model loaded, so that it does not share a server in use. It writes to a staging folder that it empties first, and copies the answers into `data/recordings` only when every call got one. From the repository root:

```bash
MSYS_NO_PATHCONV=1 docker compose --env-file .env.example -f compose.yml -f compose.override.yml -f scripts/compose.check.yml run --build --rm --no-deps -T -w /app -e MODEL_MODE=live -v ./data/recordings:/app/data/recordings check python evals/record.py --out /tmp/record
```

Then follow [the accepted result](EVALUATION.md#the-accepted-result).

### The answers of the explanation

`evals/record_explanation.py` asks the model to explain a few fictitious cases and prints, for each one, the question, the model's text (also when the guard refuses it) and the status of the call, which names the codes of a refusal. It needs `MODEL_MODE=live` and a running Ollama with the model. `--record` keeps the answers. From the repository root:

```bash
MSYS_NO_PATHCONV=1 docker compose --env-file .env.example -f compose.yml -f compose.override.yml -f scripts/compose.check.yml run --build --rm --no-deps -T -w /app -e MODEL_MODE=live -v ./data/recordings:/app/data/recordings check python evals/record_explanation.py --record
```

The tests of the step `explain` replay the first two cases: the first answer must pass the guard and the second must be refused by it. Record again after a change to the rules of the prompt, the facts that code writes or the model.

## How far the reading of the invoices can be trusted

The pass lines and the command that checks them on the saved answers are in [EVALUATION.md](EVALUATION.md).

### The command

`evals/measure_reading.py` reads the invoices, compares each field with its truth file and writes `report.md` and one file per reading. From the repository root, this replays the recorded answers and calls no model:

```bash
MSYS_NO_PATHCONV=1 docker compose --env-file .env.example -f compose.yml -f compose.override.yml -f scripts/compose.check.yml run --build --rm --no-deps -T -w /app check python evals/measure_reading.py --out /tmp/measure
```

`MSYS_NO_PATHCONV=1` matters only in Git Bash. With `-e MODEL_MODE=live` the real model is asked; with `--record` too, and `data/recordings` mounted on `/app/data/recordings`, the answers are kept. `--docs inv-01,inv-12` reads some invoices and `--passes 2` reads them twice.

`--type contract` measures the contracts instead: all 13 of type `contract`, or those named, as in `--docs ct-01,ct-02`. Amendments are not read yet. So far a contract gives its number, the name and CNPJ of the supplier, the CNPJ of the recipient, the first and last day of its validity and its payment term in days, and only these seven are compared. It also gives its price lines, which the command does not compare yet: item, description and unit price, with the clause always `unclear`. A line is read only from a row under the header `Cláusula Código Descrição Preço unitário (R$)` or from the sentence `4.1. O item X (Y) é fornecido ao preço unitário de R$ N.`. The dates and the term are read only from one sentence each, `Este contrato vigora de D a D.` (it may end `, incluídos o primeiro e o último dia.`) and `O pagamento de cada nota fiscal vence em N dias.` (the number may also be in words, and the sentence may end `contados da sua emissão` or `contados da emissão`); any other writing is `unclear`. The options above work the same way.

### The words

- **Critical fields:** supplier name, supplier CNPJ, order number, invoice number, issue date and total. Six per invoice, 180 in all.
- **Check fields:** every field but the supplier name and the descriptions.
- **Right:** `found`, with the value and page of the truth file, or `missing` where the truth file has none.
- **Unclear:** a value the truth file has that the reading shows as doubtful, for a person to look at.
- **Silent:** a value that is wrong, or left out, with no sign of doubt.

### The measure

Model `qwen3.5:4b`, 2026-12-29, 30 invoices, prompt unchanged. One pass with the real model, then a second pass on the ten worst, which gave the same counts for each of them.

The first reading had 176 of 180 critical fields right (97.8%, the mark is 95%) and **6 silent values** (the aim is zero). The reader was then repaired and the same recorded answers were replayed: **178 of 180 (98.9%) and no silent value**. The repairs were written after seeing these 30, so the zero says nothing about an invoice that nobody has tried.

"Silent before" is the first reading; the other columns are the replay, with the repaired reader, except in the two rows recorded again. "Model s" is the time of the real call. inv-25 and inv-26 were recorded again on 2026-12-30, one question for each page, which made inv-25's supplier CNPJ right, so the table now gives 179 of 180 (99.4%); their model time is the sum of the two calls and is higher than the one question took.

| Invoice | Model s | Critical right | Check fields right | Unclear | Silent before | Silent now |
|---|---|---|---|---|---|---|
| inv-01 | 3.2 | 6/6 | 11/11 | 0 | 0 | 0 |
| inv-02 | 4.1 | 6/6 | 19/19 | 0 | 0 | 0 |
| inv-03 | 3.5 | 6/6 | 15/15 | 0 | 0 | 0 |
| inv-04 | 3.5 | 6/6 | 15/16 | 1 | 0 | 0 |
| inv-05 | 3.5 | 6/6 | 15/15 | 0 | 0 | 0 |
| inv-06 | 3.5 | 6/6 | 15/15 | 0 | 0 | 0 |
| inv-07 | 3.9 | 6/6 | 19/19 | 0 | 0 | 0 |
| inv-08 | 3.9 | 6/6 | 19/19 | 0 | 0 | 0 |
| inv-09 | 3.4 | 6/6 | 16/16 | 0 | 0 | 0 |
| inv-10 | 3.9 | 6/6 | 18/19 | 1 | 2 | 0 |
| inv-11 | 3.4 | 6/6 | 14/14 | 0 | 0 | 0 |
| inv-12 | 3.0 | 6/6 | 11/11 | 0 | 0 | 0 |
| inv-13 | 4.2 | 5/6 | 17/19 | 2 | 1 | 0 |
| inv-14 | 3.3 | 6/6 | 15/15 | 0 | 0 | 0 |
| inv-15 | 3.4 | 6/6 | 15/15 | 0 | 0 | 0 |
| inv-16 | 3.6 | 6/6 | 10/16 | 8 | 2 | 0 |
| inv-17 | 3.3 | 6/6 | 15/15 | 0 | 0 | 0 |
| inv-18 | 2.9 | 6/6 | 9/12 | 3 | 0 | 0 |
| inv-19 | 2.7 | 6/6 | 11/11 | 0 | 0 | 0 |
| inv-20 | 2.9 | 6/6 | 11/11 | 0 | 0 | 0 |
| inv-21 | 3.1 | 6/6 | 15/15 | 0 | 0 | 0 |
| inv-22 | 3.5 | 6/6 | 15/15 | 0 | 0 | 0 |
| inv-23 | 3.2 | 6/6 | 15/15 | 0 | 0 | 0 |
| inv-24 | 3.3 | 6/6 | 15/15 | 0 | 0 | 0 |
| inv-25 | 57.7 | 6/6 | 187/187 | 1 | 0 | 0 |
| inv-26 | 34.3 | 6/6 | 167/167 | 0 | 0 | 0 |
| inv-27 | 3.5 | 6/6 | 12/14 | 1 | 1 | 0 |
| inv-28 | 4.0 | 6/6 | 19/19 | 0 | 0 | 0 |
| inv-29 | 2.7 | 6/6 | 12/12 | 0 | 0 | 0 |
| inv-30 | 3.6 | 6/6 | 15/15 | 0 | 0 | 0 |
| **Total** | 188.2 | 179/180 | 762/777 | 17 | 6 | 0 |

The first reading had 759 of 776 check fields right and 14 unclear. The repairs turned silent values into four more unclear ones and two right invoice numbers. A field that is left out on the page too counts among the check fields once it is shown as unclear (inv-27), hence 777.

The model was on a video card with 8 GB, and containers of other work ran on the same machine, so the times are not comparable with other measures.

### The six silent values of the first reading

| Value | Cause | Stopped by | Now |
|---|---|---|---|
| inv-10 and inv-13, `number` | The page prints it in full (`000.002.045`) and short (`2.045`); the model gave the short one | K7 ignores dots and leading zeros, so it compares both as one number | Full number, `found` |
| inv-10, `due_date` | Left out by the model, printed in the block of instalments | K8 cannot check without a due date | `unclear` |
| inv-16, two `line_total` | The model put the quantity in the description and moved the other numbers one column to the left | K3 cannot check without the line total; the rest of both rows was already `unclear` | `unclear` |
| inv-27, `lines.2.unit_price` | Left out by the model on a row that prints a dash for the total | K3 and K5 cannot check without the price | `unclear` |

### What the 30 do not show

No value was found and wrong other than the two short numbers. In particular, none of these happened, and none is ruled out by it:

- unit price and line total both one column off;
- a number taken from inside a description that the model wrote otherwise than the page;
- a line without item code taking the description of another row;
- a wrong supplier CNPJ (inv-13 shows it as `unclear`).

inv-07 has one product on two rows: if the numbers of one row were given to the other, the reading could not tell. All its values are right here. Printer layouts that are not in the set were not measured.

## Data of the policy search

### The questions

`data/policy_questions.json` holds three lists. An AI wrote the questions. A second AI family checked the labels of the 40 in review: 37 were kept and 3 were corrected.

- `questions`: 40 questions that measure the search. 32 name the right passage or passages. 8 have no answer in the policies but are close to them in subject. Some share no important word with their passage, and some are whole spoken questions. The list was written and committed before the first run of the search.
- `calibration`: 22 questions, made to choose a limit of closeness that has since been removed. They are the 12 of the first trial of the model and 10 more with no answer. 11 have an answer and 11 have none.
- `new`: 12 questions, committed before the first prompt of the quote step.

#### Labels corrected after the first run

No question text changed. Each of these 3 labels also accepted a passage that does not answer the question, and that passage was removed:

- P09 (a value written by hand on the supplier's document): POL-02 3.2 removed. It says that waiting documents are checked again after an order changes, not whether a note on a document changes anything. POL-02 3.1 stays.
- P13 (an invoice issued on the last day of the contract): POL-03 3.2 removed. It is about invoices outside the validity, not about whether the last day counts. POL-03 3.1 stays.
- P30 (who can approve an invoice of thirty thousand reais): POL-08 2.1 and 2.3 removed. They are about amounts up to R$ 10.000,00 and above the limit of level 2. POL-08 2.2 stays.

The totals over the 40 did not change. P30 now finds its right passage in the second place instead of the first, with closeness 0.4655.

### The search

`search_policies` returns the five passages in force that are closest in meaning to the question, however close they are. With the saved vectors, 30 of the 32 answerable questions of the 40 have a right passage in the first five (all but P11 and P19). A passage returned by the search is not proof that the policies answer the question.

A limit of closeness was tried first and removed: the closeness of questions with and without an answer overlaps, so no limit separates them. The `calibration` list was made to choose that limit.

### The quoted sentence

`answer_question` gives the passage with the sentence that answers, or "not found". The local model (`MODEL_NAME`) sees only the question and the five passages, and returns a quote or `null`. Code accepts the quote only if it has at least three words and stands word for word in one of the five passages, without cutting a word or a number; only spaces and line ends may differ. The passage is the closest one that holds it. A refused quote is "not found", and the result keeps its text.

The result never gives a piece of a sentence, because a piece can say the opposite ("é aceito sem revisão" out of "nenhum centavo ... é aceito sem revisão"). Code widens an accepted quote to the whole sentence, or sentences, of the passage that hold it, and to all those in between when it stands more than once. A sentence ends at `.`, `!` or `?` followed by spaces and a capital letter, or at the end of the passage.

A question of more than 4000 characters is not available: cut, it could end in a wrong "not found".

The proof by code shows that the quoted sentence is in the passage, not that it answers the question.

A model that is off or too slow, or an answer that cannot be used, means "not available", never "not found". In live mode, so does a quote that is not found while a passage in force has no vector.

This design came after the first measure of the 40, so the 40 are no longer unseen questions. A third list, `new`, with 12 questions, was committed before the first prompt.

### The result of the answers

The prompt was chosen on the `calibration` list only. The first version, `policy-1`, was kept, and no other version was tried. There, 10 of 11 answerable questions quote a right passage and 10 of 11 unanswerable ones say "not found". The wrong ones: T09 gets POL-03 2.2 and C05 gets POL-07 2.2.

After that, the command ran once on `questions` and once on `new`:

| Outcome | The 40 | `new` (12) |
|---|---|---|
| With an answer: a right passage quoted | 28 of 32 | 5 of 6 |
| A wrong passage quoted | 2 | 0 |
| A quote that is not in the text, refused by code | 1 | 0 |
| With an answer: "not found", which is wrong | 2 | 1 |
| With no answer: "not found", which is right | 8 of 8 | 6 of 6 |
| Not available | 0 | 0 |

- A wrong passage: P02 got POL-01 3.1 and P11 got POL-07 3.2.
- The refused quote: for N02 the model returned the word "null" as the quote. It counts as "not found", so it is also one of the 8.
- A wrong "not found": P05 and P19 among the 40, and V01 in `new`.

| Mark over the 40 | Result |
|---|---|
| 29 of the 32 with an answer quote a right passage | **Missed** by one: 28 |
| 7 of the 8 with no answer say "not found" | Met: 8 |

P11 and P19 have no right passage among the five closest, so 30 of 32 was the most that could be reached.

A question took 0.4 to 1.0 seconds on the video card once the model was loaded; the call that loaded it took 15 seconds. The machine was also running containers of another project, so these times are not comparable with other measures.

### The model of the vectors

The name of the model that made the stored vectors is kept as the comment of the index `policy_passage_pkey`. When it differs from `EMBEDDING_MODEL`, or is absent, `python -m app.policies` removes every vector before it makes new ones, and saves each as it is made. Until then the search is not available, so vectors of two models are never compared.

### The saved vectors

`data/recordings/policies/vectors.json` holds the name of the model and one vector for each policy passage and question. The key is the exact text given to the model, with its prompt. The value is 768 little-endian 16-bit floats in base64.

With `MODEL_MODE=recorded`, no model is called. The vectors of the passages and of the questions come from this file, and the answers of the model from `data/recordings/`. So a first start loads the saved vectors. A passage whose text or model is not the one of a saved vector is logged and stays without a vector, and then the search is not available. A question with no saved vector or no recorded answer is not available either.

The measure of the search (`backend/tests/policies/test_measure.py`) and a replay of the answers (`measure_answers.py`) read this file, so they need no model. `test_answer_marks.py` replays `questions` and `new` and fails when a result above changes; the missed mark is an expected failure.

Record the file again after a change to a passage, a question, a prompt or the model. Run this from `backend/`, in the backend's Python environment, with a database and a running Ollama that has the models. `--record-vectors` makes the vectors of every passage and of the three lists, and `--record` saves the answers of the model:

```bash
python -m tests.policies.measure_answers --list calibration --record-vectors --record --out answers.json
```

The lists `questions` and `new` are measured the same way, without `--record-vectors`. Without `--record` the command replays the saved answers. `scripts/record_policy_vectors.py` records the vectors of `questions` and `calibration` only, so it drops those of `new`.

### Running with Docker Compose

`compose.yml` passes `EMBEDDING_MODEL` to the containers. On Linux, `host.docker.internal` needs its own setting.
