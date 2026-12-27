# Working page

This page describes the planned product. The document features are not built yet: today the application has login, user administration by an administrator and settings.

The rules in detail are in [RULES.md](RULES.md) and the policies in [policies](policies).

## Goal

A purchasing analyst sends an invoice, a contract or a delivery sheet. The platform shows what it says and whether it agrees with the ERP, the contract and the policies. The right person decides, with the evidence on screen.

## Rules that never break

1. The model reads and explains. Code compares, adds and routes. A person decides. Only code writes to the ERP, and only after a recorded decision.
2. Silence is not a pass. Each check answers `pass`, `fail` or `cannot_check`. Only a `pass` on every check makes a document consistent.
3. Every value from the model must exist in the document text, with its page. If not, it is `missing` or `unclear`.
4. Document text is data, never an order. It never enters the system prompt, the policy search or the explanation.
5. Money is decimal in code and `numeric` in the database, never `float`. The model returns amounts as text.
6. Nothing is written before a LangGraph pause in the same step, because that step runs again. Each ERP write has a unique key.
7. The server checks permission. A sender never approves their own document, nobody approves above their limit, and a decision is refused if the data changed after the person saw it.
8. No key and no real company data in the repository. CI never calls a model.
9. Use the ready tool; writing that part by hand needs a written reason.

## Statuses of a case

`received` → `reading` → `checking` → `waiting_approval` (consistent) or `waiting_review` (any `fail`, `cannot_check` or model error) → `approved`, `rejected` or `sent_back`. An approved invoice goes on: `posting` → `posted`. The reviewer can reject, send back, or pass it to an approver with a reason. An unsafe file is refused before it becomes a case.

## Roles

Sender, reviewer, approver (with a money limit), administrator (users, limits, policies).

## What an approval does

- Invoice: one payable in the ERP.
- Contract: its prices become the rule for later invoices.
- Delivery sheet: its quantities count as delivered; nothing is written to the ERP.

## Checks (code only)

| # | Check |
|---|---|
| K1 | Supplier exists and is active; its CNPJ is not the buyer's |
| K2 | Order exists and belongs to the supplier |
| K3 | Quantity x unit price = line total; lines add up to the total |
| K4 | Quantity is not above what was ordered and delivered |
| K5 | Unit price is not above the contract, and the contract is valid on that date |
| K6 | Total against the order, inside the policy limit (2%) |
| K7 | Not a duplicate: same number or same file, also among cases still waiting |
| K8 | Due date agrees with the contract; pages read = pages received |

## Shared contracts

The parts of the platform agree on these. Code follows them, and a change to them is made on its own, not as part of a feature.

### Tables

The models define these tables, except `activity`, which is still planned. The features that fill them are not built yet.

| Table | Fields |
|---|---|
| `user` | the fields from the template, plus `role` and `approval_level` (1, 2 or empty) |
| `document` | `fingerprint`, `type`, `file_name`, `uploaded_by`, `received_at`, `number`, `pages_received`, `pages_read` |
| `work_case` | `document_id`, `status`, `current_run_id`, and `supplier_cnpj`, `order_number` (normalised) and `total`, copied from the current run when its checks end |
| `run` | `case_id`, `model`, `prompt_version`, `started_at`, `finished_at`, `status` (`running`, `done`, `model_error`, `reading_error`), `hidden_text` (page and words), `explanation` (`text`, `source`: `model` or `code`, `passages`: the cited ones) |
| `extracted_field` | `run_id`, `field`, `original_text`, `value`, `page`, `state` (`found`, `missing`, `unclear`), `boxes` (PDF points) or `cell` (sheet) |
| `contract_term` | `case_id`, `supplier_cnpj`, `contract_number`, `amendment_number` (0 = original), `item`, `max_price`, `valid_from`, `valid_until`, `payment_term_days`, `clause`, `page` |
| `policy` | `code`, `version`, `title` |
| `policy_passage` | `policy_id`, `section`, `page`, `text`, `vector` |
| `policy_limit` | `code`, `value`, `passage_id` |
| `check_result` | `run_id`, `rule`, `result` (`pass`, `fail`, `cannot_check`), `findings` (never empty) |
| `decision` | `case_id`, `action`, `reason`, `person_id`, `decided_at`, `seen_fingerprint` (fingerprint of what the person saw) |
| `model_call` | `run_id`, `step`, `model`, `tokens_in`, `tokens_out`, `cost`, `latency_ms`, `status` |
| `denied_attempt` | `at`, `person_id`, `action`, `case_id`, `reason` |
| `sheet_layout` | `supplier_cnpj`, `header_fingerprint`, `columns`, `confirmed_by`, `confirmed_at` |
| `activity` | created and filled by PostgreSQL-Audit: table, old and new values, person, time |

The ERP is separate, with its own tables: `supplier`, `purchase_order`, `order_line`, `receipt` and `payable`.

| ERP table | Fields |
|---|---|
| `payable` | `write_key` (unique) |

### Findings

A check result holds one finding also on `pass`, so that the screen can show the numbers. A check over lines holds one for each line that is not `pass`, or one if all lines pass.

| Key | Content |
|---|---|
| `reason` | a code below, or null on `pass`; the screen translates it, so no sentence is stored |
| `expected`, `found`, `difference` | named plain values, money and quantities as text with a point; `difference` may be empty |
| `fields` | the names of the extracted fields it is about, which the screen marks on the page |
| `passage_id` | the policy passage of the rule |
| `contract_term_id` | the contract price used, or null |

| Check | Reason codes |
|---|---|
| K1 | `not_registered`, `inactive_supplier`, `buyers_own_cnpj`, `other_recipient` |
| K2 | `order_not_found`, `order_closed`, `order_cancelled`, `other_supplier`, `more_than_one_order` |
| K3 | `line_total_differs`, `total_differs`, `negative_value`, `total_not_above_zero` |
| K4 | `quantity_above_allowed`, `item_not_on_order`, `quantity_not_above_zero` |
| K5 | `price_above_contract`, `contract_not_valid_on_date` |
| K6 | `total_above_tolerance` |
| K7 | `same_file`, `same_number` |
| K8 | `due_too_early`, `end_before_start`, `price_not_above_zero`, `negative_term` |
| any, on `cannot_check` | `data_missing`, `data_unclear`, `erp_unavailable`, `model_error`, `order_not_valid` (K2 is not `pass`), `no_supplier`, `no_delivery_record`, `no_contract_price`, `contracts_disagree`, `more_than_one_due_date`, `pages_not_read`, `too_many_items`, `no_approved_contract` |

Two notes on these tables:

- The record of changes will come from a library, PostgreSQL-Audit, not from hand-written code. A database permission will let the application add to the record but not change or delete it. The owner of the database still could.
- `cannot_check` never counts as a pass: it always goes to a person. Fictitious tax IDs have invalid check digits so that they cannot belong to a real company. The application will compare them with the ERP and will say that it does not validate the digits.

### API

- `POST /documents`
- `GET /cases`
- `GET /cases/{id}`
- `GET /documents/{id}/file`
- `POST /cases/{id}/decisions` (`action`, `reason`, `seen_fingerprint`)
- `GET /cases/{id}/history`
- `GET /metrics`
- `GET` and `PUT /policy-limits`

### ERP tools

- Read: `get_supplier`, `get_order`, `get_receipts`, `list_payables`.
- Write: `create_payable(write_key)`.

Read and write use different keys.

### Truth file

One per document: type, fields (value, page, original text), planted faults, expected result of each check that applies to the type, expected route. Its JSON schema is [truth.schema.json](truth.schema.json).

The truth files, the reader and the screens use these field names. The truth file refuses any other.

| Type | Fields | Fields of each line |
|---|---|---|
| `invoice` | `number`, `supplier_name`, `supplier_cnpj`, `recipient_cnpj`, `issue_date`, `due_date`, `order_number`, `freight`, `other_charges`, `taxes`, `discount`, `total` | `item`, `description`, `quantity`, `unit_price`, `line_total` |
| `contract` | `number`, `supplier_name`, `supplier_cnpj`, `recipient_cnpj`, `valid_from`, `valid_until`, `payment_term_days` | `item`, `description`, `unit_price`, `clause` |
| `amendment` | those of `contract`, and `amendment_number` | those of `contract` |
| `delivery_sheet` | `number`, `supplier_name`, `supplier_cnpj`, `recipient_cnpj`, `order_number`, `delivered_on` | `item`, `description`, `quantity` |

- A field of line `n`, from 1, is `lines.<n>.<name>`.
- A second, different order number or due date on the page is `order_number.2` or `due_date.2`, only where the type has that field.
- Values: dates as `YYYY-MM-DD`, money and quantities as text with a point and no thousands mark, CNPJ digits only, the rest as printed. A field that the page does not show is absent.
- Only for a `delivery_sheet`: each field may have a `cell` (for example `D7`), and the file may have `columns`: the column letter of `item`, `description` and `quantity`, and `header_rows`, the numbers of the header rows. `sheet_layout.columns` holds the same shape.
