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

## Reproducibility

The same sources and seed give equal truth files, page text, page pictures and also equal PDF and workbook bytes: the creation date of the DANFE is fixed, WeasyPrint writes no date and gets a fixed identifier, the dates inside a workbook are fixed after saving, and Faker (names of contact people) is seeded per document. This holds for one built image. A newer base image or system package (Pango, HarfBuzz, fonts) can change the bytes or the pictures; `check.sh data` then reports the committed set as out of date, and the difference has to be looked at before it is committed.
