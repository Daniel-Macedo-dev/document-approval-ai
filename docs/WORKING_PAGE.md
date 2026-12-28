# Working page

This page describes the planned product. The document features are not built yet: today the application has login, user administration by an administrator and settings.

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

These tables are planned. Only `user` exists today, without `role` and `approval_limit`.

| Table | Fields |
|---|---|
| `user` | the fields from the template, plus `role` and `approval_limit` |
| `document` | `fingerprint`, `type`, `file_name`, `uploaded_by`, `pages` |
| `work_case` | `document`, `status`, `current_run` |
| `run` | `case`, `model`, `prompt_version`, `started`, `finished`, `status` |
| `extracted_field` | `run`, `field`, `original_text`, `value`, `page`, `state` (`found`, `missing`, `unclear`) |
| `contract_term` | `contract`, `supplier`, `item`, `max_price`, `valid_until`, `clause`, `page` |
| `policy`, `policy_passage` | `version`, `section`, `page`, `text`, `vector` |
| `policy_limit` | `code`, `value`, `passage` |
| `check_result` | `run`, `rule`, `expected`, `found`, `result` (`pass`, `fail`, `cannot_check`) |
| `decision` | `case`, `action`, `reason`, `person`, `time`, `seen_fingerprint` (fingerprint of what the person saw) |
| `model_call` | `run`, `step`, `model`, `tokens_in`, `tokens_out`, `cost`, `latency`, `status` |
| `denied_attempt` | `time`, `person`, `action`, `case`, `reason` |
| `activity` | created and filled by PostgreSQL-Audit: table, old and new values, person, time |

The ERP is separate, with its own tables: `supplier`, `purchase_order`, `order_line`, `receipt` and `payable`.

| ERP table | Fields |
|---|---|
| `payable` | `write_key` (unique) |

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

One per document: type, fields (value, page, original text), planted faults, expected result of each check, expected route.
