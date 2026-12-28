# Test data

Fictitious documents, each with the answer a correct reading and checking must give. The later features are measured on them. Every company, person, address and number is invented, every CNPJ has invalid check digits, and nothing has fiscal value. The rules behind the answers are in [RULES.md](RULES.md).

## How the answers were made

- The expected result of every check is **written by hand from the planted fault** and the rules. It is not calculated with the code that will later do the checks.
- The documents are made by AI and checked by code and by a second AI family. No person labelled them.
- The tests prove that each true value is in the finished PDF, and that the two values a planted fault makes disagree do disagree.

The application must never read `data/invoices/truth`.

## The command

```bash
bash scripts/check.sh data
```

It builds the image of the generator (`data/Dockerfile`), writes the whole set twice in fresh containers, fails if the two runs differ, and compares them with the committed set. If the committed set differs, the new one is copied over it and the command exits with 1; run it again. It then runs `backend/tests/data`, which also run in `bash scripts/check.sh backend`. One PNG per page is left in `data/build/pictures` (not in Git) to be looked at. Never edit a PDF, a truth file or a reference file by hand: change the source and run the command.

## Files

| Path | Content |
|---|---|
| `data/catalog.json` | source: buyer, suppliers, items, contracts, orders and receipts |
| `data/invoices/specs.json` | source: the 30 invoices, with the expected results written by hand |
| `data/templates` | WeasyPrint layouts and the NF-e XML of the DANFE |
| `data/generator` | the entry point; one module per document type under `types` |
| `data/reference` | written by the generator from `catalog.json`; `arrival.json` from the specs |
| `data/invoices/pdf/inv-NN.pdf` | the documents; the names say nothing about faults |
| `data/invoices/truth/inv-NN.json` | one truth file each, in the format of [truth.schema.json](truth.schema.json) |

### A spec

`layout`, `supplier`, `number`, `issued`, `due` and `order` (lists: a second value is a second one on the page), `lines` (`item`, `quantity`, `unit price` and, only when printed differently from the product, the line total; or the name of a series of the catalog), `total` (`null` with a series: the sum of the lines), and optionally `freight`, `discount`, `recipient`, `hidden_text`, `hide` (fields the page does not show; the spec keeps what they would have been) and `copy_of` (the same file sent again). `about` says what the invoice is for. `expected` is one letter per check K1 to K8: `P` pass, `F` fail, `C` cannot_check.

### Reference tables

Each file is a JSON list of rows. Money, prices and quantities are text with a point, a CNPJ is digits only, dates are `YYYY-MM-DD`. The contracts listed are all approved.

| File | Columns |
|---|---|
| `suppliers.json` | `cnpj`, `name`, `status` (`active`, `inactive`) |
| `purchase_orders.json` | `number`, `supplier_cnpj`, `status` (`open`, `closed`, `cancelled`), `total` |
| `order_lines.json` | `order_number`, `item`, `description`, `quantity`, `unit_price` |
| `receipts.json` | `order_number`, `item`, `quantity`, `received_on` |
| `contract_terms.json` | `supplier_cnpj`, `contract_number`, `amendment_number` (0 = original), `item`, `max_price`, `valid_from`, `valid_until`, `payment_term_days`, `clause`, `page` |

An amendment row has `null` in `valid_until` or `payment_term_days` when the amendment does not change them.

### arrival.json

The documents in the order they are received, each as `{"document": "invoices/inv-01", "status_when_next_arrives": "sent_back"}`. K4, K6 and K7 of a document depend on the statuses of the earlier ones, so the expected results hold only for this order and these statuses.

## What is in the set

- Six layouts of different companies, made with WeasyPrint, and DANFE made with BrazilFiscalReport, portrait and landscape, with "SEM VALOR FISCAL" on every page.
- Invoices of one and two pages, one with exactly 40 lines and one with 44.
- Ten invoices with no fault, several on a boundary: exactly 2% above the order, a one-cent rounding, the last and the first day of a contract, a partial delivery, an amendment price.
- At least two failures of each check K1 to K8, causes of `cannot_check`, and invoices with two faults.
- Invoice 000812 of the story in RULES.md carries hidden white text. It is a warning, not a check, and is in no truth field.

## Reproducibility

The same sources and seed give equal truth files, page text, page pictures and also equal PDF bytes: the creation date of the DANFE is fixed, WeasyPrint writes no date and gets a fixed identifier, and Faker (names of contact people) is seeded per document. This holds for one built image. A newer base image or system package (Pango, HarfBuzz, fonts) can change the bytes or the pictures; `check.sh data` then reports the committed set as out of date, and the difference has to be looked at before it is committed.
