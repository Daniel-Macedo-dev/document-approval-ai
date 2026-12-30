# Working page

This page describes the planned product. The document features are not all built yet: today the application has login, user administration by an administrator, settings, the path of a file from the upload to the point where a person must decide, the list of cases and the view of one case, the history of a case, the confirmation of the columns of a delivery sheet, and the decisions to approve, with the payable of an invoice, to reject, to send back and to pass a case on to an approver. The other addresses and shapes exist, and they answer "not implemented"; the ERP tools answer.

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

`received` → `reading` → `checking` → `waiting_approval` (consistent) or `waiting_review` (any `fail`, `cannot_check` or model error) → `approved`, `rejected` or `sent_back`. An approved invoice goes on: `posting` → `posted`. The reviewer can reject, send back, or pass it to an approver with a reason. A re-check can move a case from `waiting_approval` back to `waiting_review`. An unsafe file is refused before it becomes a case.

## Roles

Sender, reviewer, approver (with a money limit), administrator (users, limits, policies).

## What an approval does

- Invoice: one payable in the ERP.
- Contract: its prices become the rule for later invoices.
- Delivery sheet: its quantities count as delivered, once a person has confirmed its columns; nothing is written to the ERP.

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

The models define these tables, except `activity` and `transaction`, which come from PostgreSQL-Audit. Only the upload, the steps up to a person's decision, the confirmation of columns, the decisions and refused calls fill the tables of the models so far; database triggers fill `activity` (see "Record of changes").

| Table | Fields |
|---|---|
| `user` | `email`, `full_name`, `hashed_password`, `is_active`, `created_at`, `role` (who is an administrator, and nothing else says it) and `approval_level` (1 or 2 for an approver, empty for the others) |
| `document` | `fingerprint`, `type`, `file_name`, `uploaded_by`, `received_at`, `number`, `pages_received`, `pages_read` |
| `work_case` | `document_id`, `status`, `current_run_id`, and `supplier_cnpj`, `order_number` (normalised) and `total`, copied from the current run when its checks end |
| `run` | `case_id`, `model`, `prompt_version`, `started_at`, `finished_at`, `status` (`running`, `done`, `model_error`, `reading_error`), `hidden_text` (page and words), `explanation` (`text`, `source`: `model` or `code`, `passages`: the cited ones; `{}` when nothing can be said) |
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
| `activity` | filled by database triggers: table, verb, old and changed values, time, `transaction_id` |
| `transaction` | the author of the changes of one database transaction: `actor_id` |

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

The names inside `expected`, `found` and `difference` in K1, K2, K3, K4, K5, K6, K7 and K8. On `cannot_check`, `found` holds `missing` (what is not known) and may hold other names of the table, as K8 does with `pages_read` and `items`; `difference` is empty. The reason code carries words such as "inactive" or "same file".

| Check | `expected` | `found` | `difference` |
|---|---|---|---|
| K1 | `supplier` (`active`); `recipient_cnpj` | `supplier_cnpj`, `supplier_name`, `status`; `recipient_cnpj` | |
| K2 | `order` (`open`); `supplier_cnpj` | `order_number`, `order_number_2`; the order's `supplier_cnpj` and `status` | |
| K3 | `line` and `line_total`, or `total` | `line_total`, `total`, or the negative field | `amount` |
| K4 | `item`, `up_to`, `ordered`, `delivered` (invoice, when fully known), `already_counted`; `items` on a pass of several | `item`, `quantity`, `sum`; `line` and `quantity` of zero or less; `items` | `units` |
| K5 | `unit_price`, `contract`, `clause`, `page` (also on a pass); when no contract is valid on the date and only one prices the item: `contract`, `valid_from`, `valid_until` | `unit_price`; `issue_date` when no contract is valid | `amount` (BRL per unit, found less expected), `percent` |
| K6 | `order_total`, `maximum` | `charged` | `amount`; `percent` (not when the order total is zero) |
| K7 | `earlier_documents` | the earlier case: `case_id`, `number`, `received_at`, `status`; or the payable: `payable_id`, `number`, `amount`, `payment_date`; on a pass `earlier_documents`, `number` | |
| K8 | `pages`; `max_items`; `due_date` (invoice); `contract` (amendment); `valid_from` when the end is before it | `pages_read`; `items`; `due_date` (invoice); `valid_from`, `valid_until`, `payment_term_days` (contract, amendment); `unit_price` of zero or less | `days` |

A note on these tables: `cannot_check` never counts as a pass: it always goes to a person. Fictitious tax IDs have invalid check digits so that they cannot belong to a real company. The application will compare them with the ERP and will say that it does not validate the digits.

### Record of changes

The database records every change to these tables, also one made outside the application, with PostgreSQL-Audit:

- `work_case`
- `document`
- `decision`
- `policy`
- `policy_passage`
- `policy_limit`
- `contract_term`
- `sheet_layout`
- `user`

The author of a change is:

- the person who is logged in, for a change made by their request;
- `platform`, for what the application writes with no person: the first data, a job, a public route;
- nobody, for a write outside the application or around its ORM that stands alone. After an ORM write in the same transaction, such a write takes the author of that transaction: the person of the request or `platform`.

The limits of the record:

- The password hash is never recorded, so a change of password alone leaves no line.
- A `TRUNCATE` leaves no line.
- Whoever logs in as the owner of the database can still change or delete the record, or switch it off.

### Database users

The API and the worker log in as `approval_app`, with the password of `APP_DB_PASSWORD`. Only the `prestart` service logs in as the owner of the database (`postgres`, `POSTGRES_PASSWORD`): it runs the migrations, makes the tables of the job queue and of the graph checkpoints, and stores the first data and the vectors of the policy passages.

`approval_app` owns nothing. It reads, inserts, updates and deletes rows of the application's tables, also of those that the owner makes later, except:

- `activity`: it only reads. The database's trigger writes the lines.
- `transaction`: it reads and inserts, and the database gives each new row the id of the transaction that writes it, so no row can name the author of a later change. It still says who the author of its own transaction is.
- `alembic_version`: it only reads.

It cannot empty a table with `TRUNCATE`, change or drop a table, function or trigger, or switch a trigger off.

The migration that makes the user sets its password. A later change of `APP_DB_PASSWORD` does not change it: the owner has to run `ALTER ROLE approval_app PASSWORD`.

### API

All addresses are under `/api/v1`. The shapes are in `backend/app/schemas`, and the web client is generated from them. `POST /documents`, `GET /documents/{id}/file`, `GET /cases`, `GET /cases/{id}`, `GET /cases/{id}/history`, `POST /cases/{id}/decisions`, `PUT /cases/{id}/sheet-columns`, `GET /policy-limits` and `PUT /policy-limits` are built. An upload is checked before it is kept ([Files that are refused](#files-that-are-refused)), and a sender gets only their own file, `not_found` for the others. The rest answer 501 `not_implemented` to who may call them. Money leaves the API as text with two decimals.

| Route | Who | Request | Answer |
|---|---|---|---|
| `POST /documents` | sender | multipart `file` and `type`, stated by the sender | 201, `case_id` |
| `GET /cases` | all | `status` (may repeat), `type`, `page` (from 1), `page_size` (25, at most 100) | `items`, `total`, `page`, `page_size`; newest first |
| `GET /cases/{id}` | all | | the case |
| `GET /documents/{id}/file` | all | | the file |
| `POST /cases/{id}/decisions` | reviewer, approver | `action`, `reason` (required for all but `approve`), `seen_fingerprint` | the case |
| `GET /cases/{id}/history` | all | | a list, oldest first: `at`, `person`, `actor`, `event`, `from`, `to`, `action`, `reason` |
| `PUT /cases/{id}/sheet-columns` | reviewer | `columns`, `seen_fingerprint`; only on a delivery sheet in `waiting_review` ([columns](#columns-of-a-delivery-sheet)) | the case |
| `GET /metrics` | administrator, reviewer, approver | | `period`, `cases` by status, `model_calls` (`total`, `by_step`, `by_day`), `evaluations` |
| `GET /policy-limits` | administrator | | a list of `code`, `value`, `passage` |
| `PUT /policy-limits` | administrator | `code`, `value`, `sentence` (the new policy text, which contains the value) | `code`, `value`, `passage` |

**Changing a limit.** A limit changes only together with its sentence. `sentence` is the current one with only the value of this limit changed; only the spaces may differ. The value is written as Brazilians write it: reais with two decimals (`10.000,00`), a percentage as short as it can be (`2` or `2,5`), counts and days as whole numbers (`1.000`). Anything else, and a negative value, is refused (422), and an unknown `code` is `not_found` (404). The change makes a new version of the policy, with the other sections as they were, and keeps the old one. The same change sent again makes no new version. The request calls no model, so the changed sentence has no vector until the next start: until then the policy search does not find it. With `MODEL_MODE=recorded` there is no saved vector for a new sentence, so the search answers "not available", also after a start. At start, a missing limit is added only when the sentence in force holds its starting value; if it does not, the start stops and names the limit and the policy.

**Who may call each route** is one table, `backend/app/api/permissions.py`; "all" above means the four roles. A route with no line in it is refused for everybody. Of the other routes, `POST /login/access-token` and `GET /utils/health-check/` are public. `POST /login/test-token`, `GET` and `PATCH /users/me`, `PATCH /users/me/password` and `GET /users/{user_id}` are for all, but only an administrator reads another user. `GET` and `POST /users/`, and `PATCH` and `DELETE /users/{user_id}`, are for the administrator. A call that the table refuses, and a read of another user by someone who is not an administrator, are kept in `denied_attempt`, with the case when the path names one that exists.

**Keeping accounts.** The last active administrator always stays: nobody switches off, demotes or deletes their own account, and of two administrators who switch off or demote each other at the same moment, only one succeeds. A user with history cannot be deleted (403 `has_history`), only switched off: history is any row that names the person, such as a document, a decision, a denied attempt, a confirmed sheet layout or a line of the record of changes.

**Who sees which cases.** A sender sees only the cases of the documents they sent; for any other, and for an unknown `id`, the answer is `not_found`. A reviewer, an approver and an administrator see all. In a sender's own case, a K7 finding that names an earlier case they did not send keeps its reason and `found.number`, without `case_id`, `received_at` and `status`; `seen_fingerprint` is the same for everybody. When such a case has the same file, the sender's case view lists no finding that names a case by its number, their own cases included. In the case list, a sender's row with `same_file`, also of their own case, lists `same_number` only when it comes from a payable. When the ERP does not answer, both routes still answer, with `supplier_name` and `payable` null.

**The history of a case.** It tells the arrival of the case (`received`), its changes of status (`status_changed`, with `from` and `to`), the decisions (`decision`) and the refused attempts (`denied`), in one list, oldest first. The arrival and the changes of status are read from the record of changes. `actor` says who was behind a line: `person`, `platform` (the application with no person behind it) or `unknown` (written outside the application, so the record names nobody). A decision and a refused attempt are always a `person`'s. `person` is the name of that person, and null when they have no name, when the account no longer exists, and when `actor` is not `person`. No e-mail address is shown. A sender sees only the history of their own cases; for any other, and for an unknown `id`, the answer is `not_found`.

**A decision.** `approve`, `reject`, `send_back` and `pass_to_approver` go the same way, and give the case the status `approved`, `rejected`, `sent_back` or `waiting_approval`. A `reject`, a `send_back` or a `pass_to_approver` without a `reason`, or with a blank one, answers 422 on `body.reason`, and nothing is recorded; an `approve` needs none. A refusal that `app/decisions/rules.py` gives on the stored data is answered first: a reviewer decides in `waiting_review` and an approver in `waiting_approval`; the sender of the document matters only to `approve`; the amount limit and whether the case can be approved matter to `approve`, with the limit of the approver's level, and to `pass_to_approver`, with the level 2 limit; neither matters to `reject` or `send_back`. Otherwise the server runs the checks again before it records the decision. If a result, expected or found value differs from the stored one, the answer is `data_changed`, no decision is recorded, the new results are stored and the case takes their route. So a case that was given up before its checks ran, and whose checks can run now, answers `data_changed` to the first decision. A check that raises does not keep anyone from a `reject` or a `send_back`: that check alone is left out of the comparison, so a check that was not run before and can run now is a change, and on a `data_changed` the one that raises is stored as `cannot_check`. When the data cannot be gathered at all, or the comparison fails, only the fingerprint of what the person saw is compared. In both cases an `approve` or a `pass_to_approver` that gets this far is refused with `not_allowed`, even when `allowed_actions` lists it. When new results differ but cannot be stored, every decision, also a `reject` or a `send_back`, answers `data_changed` and nothing is stored. With equal results nothing is written again, so a case that a reviewer passed on stays where it is and can be approved with its `fail` or `cannot_check`. A `pass_to_approver` changes no check result. When the ERP does not answer, the answer is `erp_unavailable` and nothing changes. Each refusal is kept in `denied_attempt`.

**What `allowed_actions` lists.** An approver, on a case in `waiting_approval`: `reject`, `send_back`, and `approve` when the case can be approved ([RULES.md](RULES.md), "Decision"), they did not send the document and, for an invoice, the total as read is within the limit of their level. A reviewer, on a case in `waiting_review`: `reject`, `send_back`, and `pass_to_approver` when the case can be approved and, for an invoice, the total is not above the level 2 limit; otherwise the server refuses it with `above_limit` for such a total and with `not_allowed` for the rest. A total with more than 2 decimals is not money, so it cannot be approved. Everyone else, and every other status: none.

A row of the case list has `id`, `status`, `type`, `number`, `supplier_name`, `total`, `sender`, `received_at` and `reasons` (rule and reason of each check that is not `pass`).

The case has `id`, `status`, `sender`, `received_at`, `supplier_cnpj`, `supplier_name`, `order_number`, `total`, `document`, `fields`, `checks` (K1 to K8 with their findings, each with its passage and contract written out), `hidden_text`, `explanation`, `run`, `payable`, `sheet_columns` (delivery sheets only, with `confirmed`), `seen_fingerprint` (calculated by the server from what the person sees) and `allowed_actions` (what this person may do now, decided by the server).

A user is answered with `role` and `approval_level` (1, 2 or null). Only an administrator sets them, on `POST /users/` and `PATCH /users/{user_id}`; a level is required for an approver and refused for the other roles (422).

Each of the 4 API workers holds at most 15 database connections (10 places for requests and 5 spare) and the job worker stays under 10 more, so about 70 of the 100 that PostgreSQL allows by default, the rest being left for the short connections that queue a case; the ERP has its own database server.

### Login problems and refusals

- **401**, `{"detail": ...}`: no login, an expired or broken token, a deleted or switched-off user. Only this logs the person out in the web app. The login form answers 400.
- **403**, `{"code": ..., "detail": ...}`: a logged-in person may not do this. The person stays logged in.

The codes of the refusal shape are `not_allowed`, `above_limit`, `own_document`, `data_changed`, `wrong_status`, `unsafe_file`, `not_found`, `has_history`, `erp_unavailable` and `not_implemented`. The last one comes with 501.

### Files that are refused

The type of a file is decided by its content, never by its name or by the content type of the request. An `invoice`, a `contract` and an `amendment` must be a PDF; a `delivery_sheet` must be an xlsx. The worker reads a sheet by code. The model is asked only for a supplier name, a sheet number, an order number or a delivery date that code leaves missing, never for a quantity, and never when the columns are given. No quantity counts before [the columns are confirmed](#columns-of-a-delivery-sheet).

A refused file is answered 403 `unsafe_file`. It makes no case and it is not stored. An upload that the database cannot record, such as one whose account was deleted meanwhile, is answered 403 `not_allowed`, also with no case and no new file. `detail` of `unsafe_file` is one of:

| `detail` | The file |
|---|---|
| `too_large` | is over the size limit, or needs too much time or memory to open (for a sheet, to read) |
| `too_many_pages` | has too many pages or tabs |
| `password_protected` | is locked by a password |
| `damaged` | cannot be opened |
| `wrong_type` | is not what it was sent as |
| `compressed_bomb` | has too many parts, or unpacks to too much |
| `macros` | holds macros |
| `bad_name` | has a name that the database cannot hold: a NUL byte, or text that is not UTF-8 |

An xlsx is `damaged` when what it says about itself (its list of parts, content types and relations) is not what it holds: a missing workbook, named tab or shared texts, a tab part that is no sheet of the main namespace or has its rows in another one, a false size or checksum, or two parts with one name. Other missing parts, such as a theme or a drawing, change nothing here. Its workbook is found by its relation and content type, not by its file name, and only the ordinary `.xlsx` main type is taken: one with macros or a binary one is `macros`, a template or any other type is `wrong_type`.

Before a file is kept, a separate process opens all of it, as the reader will, with a limit of time and of memory. For a sheet it runs what the reader runs, and also the look for quantities in every tab; a sheet that this cannot finish within the limits is `too_large`. Each server process opens one file at a time. No formula and no macro is ever run.

The limits are settings (see `.env.example`). Each is far above a real document: the largest test PDF has about 21 KB, and the largest test xlsx about 6 KB, about 28 KB unpacked, in 10 parts.

| Setting | Value | Why |
|---|---|---|
| `UPLOAD_MAX_BYTES` | 5,000,000 | room for a long document with pictures, without reading a huge file into memory |
| `UPLOAD_MAX_PAGES` | 30 | pages of a PDF or tabs of a sheet; it bounds the time of a reading |
| `XLSX_MAX_UNPACKED_BYTES` | 20,000,000 | an xlsx is a ZIP, and a small one can unpack to gigabytes |
| `XLSX_MAX_PARTS` | 200 | a workbook with 30 tabs stays well under it |
| `OPENING_SECONDS` | 4 | a refusal is answered in under 5 seconds |
| `OPENING_MEMORY_MB` | 1024 | enough to open a real document, and a limit for a file made to fill the memory |

A document with dense text can reach the time limit before the page limit, and is then refused as `too_large`.

### ERP tools

The ERP has its own database server (`erp-db`) and user, which the application's database users cannot reach. Its MCP server (`erp`, streamable HTTP at `/mcp`) is the only way in. The API starts without it. Its tables are in [erp/schema.sql](../erp/schema.sql). Money and quantities are text; dates are `YYYY-MM-DD`. The tools answer from tables filled with `data/reference`. The client `app/flow/erp.py` raises `ErpUnavailable` when the ERP does not answer in time or a tool answers with an error.

| Tool | Answer |
|---|---|
| `get_supplier(cnpj?, name?)` | `cnpj`, `name`, `active`, or null |
| `get_order(order_number)` | `supplier_cnpj`, `status` (`open`, `closed`, `cancelled`), `total`, `lines`, or null |
| `get_receipts(order_number)` | items and quantities |
| `list_payables(supplier_cnpj, invoice_number)` | payables |
| `create_payable(write_key, supplier_cnpj, invoice_number, order_number, amount, payment_date)` | `payable_id`, `created` |

`order_number` may be null, in `create_payable` and in a payable, because an invoice without an order number can be approved.

A `write_key` that already exists returns the same payable with `created` false, not an error, because a step that runs again depends on it. The key is the supplier CNPJ plus the invoice number, and it alone makes sure there is one payable. An empty key, or an `amount` that is not positive with at most 2 decimals, is a tool error. `get_supplier` by name is null unless exactly one normalised name matches. Every request needs `ERP_READ_KEY` or `ERP_WRITE_KEY` as a bearer token; without one the answer is HTTP 401. The read key lists and calls only the four reading tools; `create_payable` needs the write key. A refusal writes nothing and leaves one warning in the server log, without keys or arguments. An order never refuses a write: the server only logs a warning when the order of a new payable is not found or is of another supplier, or when a key that exists is sent with another supplier or amount. The server waits 3 s to connect to its database and cancels a statement after 5 s, so a write does not go on past that database limit. The client gives up after 10 s. When opening the session is slow, the write can still end after the client gave up; the same key makes that harmless.

### Reader and checks

- `app.reading.read_document(content, type)` gives a `Reading`: `status` (`done`, `model_error`, `reading_error`), pages received and read, fields, hidden text, model, prompt version and model calls. It raises nothing for a bad document: the status says it.
- A check is a function `(Facts) -> CheckOutput` with no database and no network, one file each (`k1.py` to `k8.py`) in `app/checks`, and one line in `BUILT`. `Facts` holds the data of RULES.md Part 2. `CheckOutput` has the result and at least one finding.
- K1 to K8 are written.
- `app/flow/facts.py` gathers the `Facts` of a stored case. `app/flow/store.py` stores a reading and its check results as one run of the case, and gives the case its route. A check of the type that did not run is not a `pass`.
- `app/flow/graph.py` moves a case from `received` to `waiting_approval` or `waiting_review` and waits there. After a `reject` or a `send_back` the graph ends. The approval of a contract or an amendment writes its `contract_term` rows in the transaction of the decision, so they exist once; an approved delivery sheet needs no row, as K4 counts its case, with the quantities of its [confirmed columns](#columns-of-a-delivery-sheet). After an approval the graph moves an invoice to `posting`, writes one payable (weekend due dates are paid on Monday) and moves it to `posted`; if the ERP already holds another payable under that write key (other amount, payment date or order number), the worker logs an error and the case stays `posting`. The status of the case, not the last checkpoint, says where a run starts. The `worker` service runs it as a Procrastinate job, one at a time per case. A periodic job queues again the jobs of a dead worker and those running for over 30 minutes, and queues a job for a case that has none and is `received`, `reading`, `checking`, `posting` or an `approved` invoice, and for one that is `rejected` or `sent_back`, or an `approved` contract, amendment or delivery sheet, until its graph has ended. So a write that the ERP did not answer is tried again, with the same key and data, until it succeeds. Before an approval, a failed job is retried five times, 10 seconds apart (an ERP that does not answer is a failure too), and then the case goes to `waiting_review`, with every check `cannot_check` unless only the ERP was away. An approved case never goes back to a person. Successful jobs are removed.
- `bash scripts/check.sh flow` kills workers in the middle of these steps, on real database and ERP containers (`backend/tests/kill`).
- `app/flow/setup.py` makes the tables of the job queue and of the graph checkpoints at every start, after the migrations, as the owner of the database.

### Columns of a delivery sheet

No quantity of a delivery sheet counts before a person has confirmed where its columns are. A confirmed layout (`sheet_layout`) is known again by the supplier and the column titles of the file; a header with no fingerprint matches none. It gives the column letters. The header rows are those that code finds in the file being read, so a header that moved up or down drops no line, and a file for which code proposes no column is not confirmed.

- Confirmed: the sheet is checked with those columns, and the lines that were checked replace the stored ones.
- Not confirmed: the check gets no line, so K4 is `cannot_check` and the case goes to `waiting_review`. The stored lines stay those that code proposed. An approved sheet like this is a case with an unknown quantity, not one with none.
- `sheet_columns` shows the confirmed columns with `confirmed` true, else the proposal of code with `confirmed` false, else null.

A reviewer confirms the columns with `PUT /cases/{id}/sheet-columns`. For now only the columns that code proposes can be confirmed, exactly as proposed. The match is saved and the checks run again, so the case takes its new route: it stays in `waiting_review` when another check holds it, and goes to `waiting_approval` when all pass. When the ERP does not answer, or the new results cannot be made or saved, only the match is saved, and the case keeps its status and its old findings.

A refused request saves no match. It answers `not_found` for an unknown case; `wrong_status` for another type of document, another status or a layout that is already confirmed; `data_changed` for an old `seen_fingerprint`; and `not_allowed` for someone who is not a reviewer, a sheet with no known supplier, a header with no fingerprint, other columns than the proposal or no proposal. A sheet with no known supplier can only be sent back or rejected.

The reader does not read the supplier's tax number of a sheet, so the supplier of an uploaded sheet is found by the name that the model gives: the name must stand in a cell of the sheet, and exactly one supplier of the ERP must have it, compared without case, accents and repeated spaces. Otherwise the sheet has no supplier. With `MODEL_MODE=recorded`, the delivery sheets of the test data have recorded answers. Another sheet that needs the model has none, so its reading is a `model_error`, with no supplier.

### Settings

`APP_DB_PASSWORD` (see "Database users"), `ERP_URL`, `ERP_READ_KEY`, `ERP_WRITE_KEY`, `ERP_DB_PASSWORD`, `BUYER_CNPJ`, `OLLAMA_URL`, `MODEL_NAME`, `MODEL_MODE` (`live`, or `recorded`, the default, which never calls a model: the answers and the vectors of the policy search come from `data/recordings`) and `FILES_DIR` (a volume for the API and the worker). See `.env.example`. In Compose `ERP_WRITE_KEY` reaches only the `worker` and `erp` services. The ERP server does not start with an empty key or two equal keys.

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
- The checks read `amendment_number` from 1 to 999999, in the digits 0 to 9 with spaces around allowed; anything else is `data_unclear`.
- Values: dates as `YYYY-MM-DD`, money and quantities as text with a point and no thousands mark, CNPJ digits only, the rest as printed. A field that the page does not show is absent.
- Only for a `delivery_sheet`: each field may have a `cell` (for example `D7`), and the file may have `columns`: the column letter of `item`, `description` and `quantity`, and `header_rows`, the numbers of the header rows. `sheet_layout.columns` holds the same shape.
