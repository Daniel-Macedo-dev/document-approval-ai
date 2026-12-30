# Document Approval AI

[Português](README.pt-BR.md)

A local AI model reads purchasing documents, code checks them against the ERP, the contracts and the company policies, a person decides, and only code writes the payment.

<!-- VIDEO: put the demo video, or its link, here -->

This is a portfolio project. All its data is invented: no real company or person. It ran on one Windows PC with a video card of 8 GB, with the model `qwen3.5:4b` on Ollama. The screens are in Portuguese and in English.

## What it does

- Reads invoices and contracts in PDF and delivery sheets in xlsx.
- Checks them by code, and shows the numbers and the policy section behind each check.
- Writes a payable to a test ERP only after a person approves the invoice, and only once.

In the story of the test data, invoice 000812 is stopped: its price is above the contract, and its page hides an order to approve it. Invoice 000819, of the same purchase order, is approved by a person and posted to the test ERP once.

## Does it work?

Measured on the 30 invented invoices of the test set ([how](docs/EVALUATION.md)):

| Measure | Result |
|---|---|
| Critical fields read right | 179 of 180 (99.4%) |
| All fields read right | 919 of 937 (98.0%) |
| Wrong values with no sign of doubt | none measured |
| Invoices with a planted fault that passed every check | 0 of 20 |
| Good invoices held for a person without need | 1 of 10 |

<!-- LAST MEASURE: put the numbers of the last measure here -->

What these numbers do not prove:

- The reader was repaired after its mistakes on these same 30 invoices. They say nothing about an invoice nobody has tried.
- Zero of 20 can still hide an error rate of about 14%, at 95% confidence.
- Contracts and delivery sheets are not measured.
- The measure runs the reading and the checks, not the whole product, and takes contract prices from a reference table.
- The documents were made by AI and checked by code and by a second AI family. No person labelled them.

Also tested: forbidden direct calls to the running backend and ERP change nothing, such as approving your own document, approving above your limit or writing to the ERP with the wrong key ([security checks](docs/SECURITY.md)). A worker killed right after it wrote a payable, then started again, leaves one payable.

## What 1.0 does not do

- It does not read amendments. If one is sent, it goes to review with its checks marked as not made.
- A price read from a contract has its page, but no clause.
- Code chooses the columns of a delivery sheet. No person confirms them, and no check asks for it, so a sheet read from the wrong column can reach the approver. The page does not show the spreadsheet beside the values. Wrong columns cannot be corrected: the sheet is sent back.
- A second order number in an unusual place of a sheet can be missed.
- A delivery sheet with many thousand lines is read fast, but the checks that follow, for it and for every later document, become slow.
- The page has a button to approve only. Rejecting, sending back, passing a case to an approver and reading its history are done through the API.
- The page shows one short reason why a case waits. It does not show the longer explanation that code writes. A version written by the model exists and is switched off.
- There is no Metrics page: its route answers "not built".
- When the model leaves out the content of one whole page of an invoice of several pages, nothing on the screen says so, and a subtotal can then stand as the total.
- With a contract laid out unlike the test contracts, the model may give the number of an older contract, or the tax number of the other party, and the screen can show it as sure. A sentence that changes all prices at once, such as a general discount, is not noticed. The approver compares with the page beside the fields.
- Hidden text is caught when it is white, very small or off the page, not when it is hidden in other ways. There is no OCR.
- No screen searches the policies.
- It was not tested with a set of documents made to attack it, nor examined on documents never seen.

## How it is built

The model reads what code cannot. Code checks and explains. A person decides. Only code pays.

```mermaid
flowchart TD
    file([PDF or spreadsheet]) --> open[Code opens the file<br/>and sets hidden text aside]
    open -->|invoice or contract: visible text<br/>sheet: cells for the supplier name only| model[Local model reads]
    open -->|sheet: all other values| proof
    model -->|values| proof[Code looks for each value<br/>in the document]
    proof --> check[Code checks and says why]
    erp[(Test ERP, through MCP)] -->|read key| check
    rules[(Policies and<br/>approved contracts)] --> check
    check --> person{A person decides}
    person -->|approves a contract| rules
    person -->|approves an invoice| pay[Code writes the payable]
    pay -->|write key, once| erp
```

A value that code cannot find in the document is marked as unclear, and a check that needs it does not pass. Every case waits for a person, also one that passes every check. The model never checks, decides or pays. The flow of a case, as LangGraph draws it from the real graph, is in [docs/FLOW.md](docs/FLOW.md).

It runs on FastAPI, React, PostgreSQL and LangGraph, with a simulated ERP reached through MCP. It started from FastAPI's official [Full Stack FastAPI Template](https://github.com/fastapi/full-stack-fastapi-template), under the MIT licence ([LICENSE](LICENSE)). Tools, versions and licences are in [docs/TOOLS.md](docs/TOOLS.md).

## Decisions

- [Read the text of a PDF with PDFium](docs/decisions/0001-pdf-reader.md)
- [Search the policies by meaning only](docs/decisions/0002-search-policies-by-meaning-only.md)
- [Put the ERP behind an MCP server with two keys](docs/decisions/0003-erp-behind-mcp-with-two-keys.md)
- [Pause the flow of a case for a person](docs/decisions/0004-pause-the-flow-for-a-person.md)
- [Test with recorded answers of the model](docs/decisions/0005-recorded-answers-in-ci.md)
- [A person confirms the columns of a sheet once](docs/decisions/0006-confirm-the-columns-of-a-sheet-once.md) (not built yet)

The rules of the checks are in [docs/RULES.md](docs/RULES.md).

## How to start it

You need Docker with Compose. From the repository root:

```bash
cp .env.example .env
docker compose up --build
```

Open <http://localhost:8000> (the port is `API_PORT` in `.env`). The first administrator is `FIRST_SUPERUSER` with `FIRST_SUPERUSER_PASSWORD`. The values in `.env.example` are public development values. In **Administration**, create a sender, a reviewer and an approver with an approval level.

**The model.** By default (`MODEL_MODE=recorded`) no model is called: answers recorded from a real run are replayed for the invoices and contracts in [data](data). Other files go to review, and so do delivery sheets, which have no recording. To use the real model, run [Ollama](https://ollama.com), pull the models, set `MODEL_MODE=live` in `.env` and start again. On Linux, also set `OLLAMA_URL` to an address the containers can reach.

```bash
ollama pull qwen3.5:4b
ollama pull embeddinggemma
```

**A case that passes every check.** On a new installation:

1. As the sender, send `data/contracts/pdf/ct-01.pdf` with the type **Contract**.
2. As the approver, approve it. Its price is now the rule.
3. As the sender, send `data/invoices/pdf/inv-12.pdf` (invoice 000819) as an **Invoice**, before any other invoice.
4. As the approver, approve it. It becomes a payable in the test ERP.

**The checks** run in Docker. On Windows you need only Docker and Git Bash.

```bash
bash scripts/check.sh all
# or one of: lint backend flow web e2e attacks client data evals secrets
```
