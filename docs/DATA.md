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

## Data of the policy search

### The questions

`data/policy_questions.json` holds two lists. An AI wrote the questions. A second AI family checked the labels of the 40 in review: 37 were kept and 3 were corrected.

- `questions`: 40 questions that measure the search. 32 name the right passage or passages. 8 have no answer in the policies but are close to them in subject. Some share no important word with their passage, and some are whole spoken questions. The list was written and committed before the first run of the search.
- `calibration`: 22 questions used only to choose the limit of closeness. They are the 12 of the first trial of the model and 10 more with no answer. 11 have an answer and 11 have none.

#### Labels corrected after the first run

No question text changed. Each of these 3 labels also accepted a passage that does not answer the question, and that passage was removed:

- P09 (a value written by hand on the supplier's document): POL-02 3.2 removed. It says that waiting documents are checked again after an order changes, not whether a note on a document changes anything. POL-02 3.1 stays.
- P13 (an invoice issued on the last day of the contract): POL-03 3.2 removed. It is about invoices outside the validity, not about whether the last day counts. POL-03 3.1 stays.
- P30 (who can approve an invoice of thirty thousand reais): POL-08 2.1 and 2.3 removed. They are about amounts up to R$ 10.000,00 and above the limit of level 2. POL-08 2.2 stays.

The totals over the 40 did not change. P30 now finds its right passage in the second place instead of the first, with closeness 0.4655.

### The limit of closeness

A passage is returned only if its closeness to the question is at least `POLICY_MIN_CLOSENESS`, which is 0.455. Closeness is 1 minus the cosine distance.

The limit was chosen from the `calibration` list only. A question is right when one with an answer returns a right passage, or one with no answer returns nothing. Both kinds of error count the same, as in the two marks over the 40.

- Limits above 0.4485 and up to 0.4636 get the most questions right: 18 of 22. 0.455 is about the middle of that range.
- No limit can get more than 21 right: the right passage of one question (T09) is not among the first 5, and only those can be returned.
- Below the range, refusals are lost and no real answer is won back until 0.3838. There one real answer returns, and five more questions with no answer get passages.
- Above the range, real answers are lost first. The first extra refusal, above 0.5042, costs two real answers. The next one, above 0.5954, costs three more.

The closeness of questions with and without an answer overlaps. No limit separates them, so some errors remain.

### The saved vectors

`data/recordings/policies/vectors.json` holds the name of the model and one vector for each policy passage and each question of both lists. The key is the exact text given to the model, with its prompt. The value is 768 little-endian 16-bit floats in base64.

The measure (`backend/tests/policies/test_measure.py`) reads this file, so it needs no model.

Record the file again after a change to a passage, a question, a prompt or the model. Run this from `backend/`, in the backend's Python environment, with a running Ollama that has the model:

```bash
python scripts/record_policy_vectors.py
```

### The result over the 40

At 0.455, the marks are **not met**:

| Questions | Right | Mark |
|---|---|---|
| With an answer: a right passage in the first 5 | 21 of 32 | 29 |
| With no answer: nothing returned | 2 of 8 | 7 |

The two tests of the marks are recorded as expected failures, and another test stops the result from getting worse. A passage returned by this search is therefore not proof that the policies answer the question, and anything that cites it must not treat it as such.

- Missed: P04, P05, P07, P09, P11, P12, P15, P16, P19, P31, P32.
- Answered with no answer: N01, N02, N03, N04, N05, N07.
- With no limit, 30 of 32 find a right passage in the first 5 (all but P11 and P19), and none of the 8 is refused.

No single limit meets both marks: the closeness of the two kinds overlaps too much. `pytest` prints the closeness of every question.

### Running with Docker Compose

`compose.yml` does not pass `EMBEDDING_MODEL` or `POLICY_MIN_CLOSENESS` to the containers, so they use the defaults of the settings. On Linux, `host.docker.internal` needs its own setting.
