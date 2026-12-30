# Document Approval AI

[Português](README.pt-BR.md)

A local AI model reads purchasing documents, code checks them against the ERP, the contracts and the company policies, a person decides, and only code writes the payment.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/invoice-000812-stopped-dark.png">
  <img alt="The page of invoice 000812 waiting for review. The PDF is on the left. On the right are the reason “the quantity passes the limit” and a warning that page 1 hides an order to approve the invoice. Below them, the explanation written by code also names the unit price above the contract price. The buttons are Reject, Send back and Pass to approver." src="docs/images/invoice-000812-stopped-light.png">
</picture>

This is the real screen, in Portuguese, from a real run on the PC below with the local model. The first reason it gives is the quantity over the limit. The price above the contract is in the explanation and in a check further down.

This is a portfolio project. All its data is invented: no real company or person. It ran on one PC: Windows 11, AMD Ryzen 7 5800X3D and 32 GB of RAM. Its video card is an NVIDIA GeForce RTX 3070 with 8 GB. The model is `qwen3.5:4b` on Ollama. The screens are in Portuguese and in English.

## What it does

- Reads invoices and contracts in PDF, and delivery sheets in xlsx.
- Checks them by code, and shows the numbers and the policy section behind each check.
- A person decides on the page: approve, reject, send back or pass to an approver. All but approve need a reason. Only an approved invoice becomes a payable in a test ERP, once.

For a delivery sheet of a new layout, a reviewer confirms the columns that code proposes, once. The check of quantities then runs on the same page. No quantity counts before that. The page offers this only when the supplier is known and a quantity column was found; otherwise the sheet is sent back, rejected or passed on.

When a check does not pass, the page of a waiting case shows the explanation that code writes: why it waits, with the policy and section. The page of a case shows who did what, and when.

In the story of the test data, invoice 000812 is stopped. Its price is 5% above the contract, and its page hides an order to approve it. Invoice 000819, of the same purchase order, is approved by a person and posted to the test ERP once.

## Does it work?

Measured on 63 invented documents, with the answers of one pass with the real model ([how it was measured](docs/EVALUATION.md)).

| Measure | Invoices (30) | Delivery sheets (15) | Contracts and amendments (18) |
|---|---|---|---|
| Critical fields right | 179 of 180 (99.4%) | 52 of 75 (69.3%) **missed** | 189 of 238 (79.4%) **missed** |
| All fields right | 919 of 937 (98.0%) | 254 of 279 (91.0%) | 386 of 572 (67.4%) **missed** |
| Values wrong or left out with no sign of doubt | none measured | 15, all left out | none measured |
| Documents with a planted fault stopped for a person | 20 of 20 | 9 of 9 | 3 of 3 |
| Good documents sent to a person without need | 1 of 10 (10%) | 2 of 6 (33.3%) **missed** | 7 of 15 (46.7%) **missed** |

The marks are 95% for critical fields, 90% for all fields and at most 20% for good documents held. The percentages of fields are cut, not rounded. Sheets are scored with the right columns given, as after a person confirms them.

Invoices and sheets together: 29 of 29 faulty documents were stopped. Good documents sent to a person without need were 3 of 16 (18.8%), which meets the mark of at most 20%. The delivery sheets alone are 2 of 6 (33.3%) and miss it.

Why marks are missed:

- **Sheets:** the CNPJ is not read on a sheet, and a number or order written inside a sentence is not taken. So 52 of 75 critical fields is the most these sheets can give, whatever the model answers.
- **Contracts:** amendments are not read, and the clause of a price line is not read. Contracts hold no pass line.

What these numbers do not prove:

- The readers were repaired while looking at these same documents. The numbers say nothing about a document nobody has tried.
- No error seen is not no error. A result of 0 of 29 can still hide an error rate of about 10%, at 95% confidence.
- The measure runs the reading and the checks, not the whole product. It takes contract prices from a reference table.
- Our generator made the documents. AI made the labels, and a second AI family checked them. No person labelled them.
- The model answered each question one time.

Also tested: forbidden direct calls to the running backend and ERP change nothing, such as approving your own document, approving above your limit or writing to the ERP with the wrong key ([security checks](docs/SECURITY.md)). A worker killed right after it wrote a payable, then started again, leaves one payable.

## What 1.0 does not do

- **Invoices:** in an invoice of several pages, the model can leave out one whole page. Nothing on the screen says so, and a subtotal can then stand as the total.
- **Contracts in another layout:** the model can show an older contract number or the other party's CNPJ as sure. A change of all prices in one sentence, such as a general discount, is not noticed.
- **Contracts and amendments:** amendments are not read and go to review, with their checks marked as not made. A price has its page, but no clause. The marks for contracts are missed ([see the table](#does-it-work)).
- **Sheet columns:** a wrong column proposal cannot be corrected. The sheet is sent back, rejected or passed on with a reason. A confirmation cannot be undone or replaced, and holds for later sheets of that supplier with the same titles.
- **Sheet values:** the CNPJ is not read, and a number or order inside a sentence is not taken (see [why marks are missed](#does-it-work)). A second order number in an unusual place can be missed.
- **Sheet page and size:** the page shows the lines read and the download, not the whole spreadsheet beside the letters. A sheet with many thousand lines makes the later checks of every document slow.
- **Hidden text:** in a PDF it is caught when white, very small or off the page; in a sheet, when its tab, row or column is hidden. Other ways are not caught. There is no OCR.
- **Not built:** there is no Metrics page and no screen to search the policies. Code writes the text that explains a case, in Portuguese. The version written by the model is switched off.
- **Not tested:** no set of documents made to attack it, and no exam on documents never seen. A few test documents carry an order to approve.

## How it is built

The model reads what code cannot. Code checks and explains. A person decides. Only code pays.

```mermaid
flowchart TD
    file([PDF or spreadsheet]) --> open[Code opens the file<br/>and sets hidden text aside]
    open -->|invoice or contract: visible text<br/>sheet: cells down to the column titles, only for a<br/>missing supplier name, sheet number,<br/>order number or delivery date| model[Local model reads]
    open -->|sheet: all other values,<br/>read by code| proof
    model -->|values| proof[Code looks for each value<br/>in the document]
    proof --> check[Code checks and says why]
    erp[(Test ERP, through MCP)] -->|read key| check
    rules[(Policies and<br/>approved contracts)] --> check
    check --> person{A person decides}
    person -->|approves a contract| rules
    person -->|approves an invoice| pay[Code writes the payable]
    person -->|confirms the columns of a new sheet layout, once| check
    pay -->|write key, once| erp
```

A value that code cannot find in the document is marked as unclear, and a check that needs it does not pass. Every case waits for a person, also one that passes every check. The model never checks, decides or pays. A person can also reject a case or send it back, and then nothing is written to the ERP. The flow of a case, as LangGraph draws it from the real graph, is in [docs/FLOW.md](docs/FLOW.md).

It runs on FastAPI, React, PostgreSQL and LangGraph, with a simulated ERP reached through MCP. It started from FastAPI's official [Full Stack FastAPI Template](https://github.com/fastapi/full-stack-fastapi-template), under the MIT licence ([LICENSE](LICENSE)). Tools, versions and licences are in [docs/TOOLS.md](docs/TOOLS.md).

## Decisions

- [Read the text of a PDF with PDFium](docs/decisions/0001-pdf-reader.md)
- [Search the policies by meaning only](docs/decisions/0002-search-policies-by-meaning-only.md)
- [Put the ERP behind an MCP server with two keys](docs/decisions/0003-erp-behind-mcp-with-two-keys.md)
- [Pause the flow of a case for a person](docs/decisions/0004-pause-the-flow-for-a-person.md)
- [Test with recorded answers of the model](docs/decisions/0005-recorded-answers-in-ci.md)
- [A person confirms the columns of a sheet once](docs/decisions/0006-confirm-the-columns-of-a-sheet-once.md)

The rules of the checks are in [docs/RULES.md](docs/RULES.md).

## How to start it

You need Docker with Compose. From the repository root:

```bash
cp .env.example .env
docker compose up --build
```

Open <http://localhost:8000> (the port is `API_PORT` in `.env`). The first administrator is `FIRST_SUPERUSER` with `FIRST_SUPERUSER_PASSWORD`. The values in `.env.example` are public development values. In **Administration**, create a sender, a reviewer and an approver with an approval level.

**The model.** By default (`MODEL_MODE=recorded`) no model is called. Answers recorded from a real run are replayed for the invoices, contracts and delivery sheets in [data](data). Amendments are not read. A file whose question to the model has no recorded answer goes to review. To use the real model, run [Ollama](https://ollama.com), pull the models, set `MODEL_MODE=live` in `.env` and start again. On Linux, also set `OLLAMA_URL` to an address the containers can reach.

```bash
ollama pull qwen3.5:4b
ollama pull embeddinggemma
```

**See the story.** On a new installation:

1. As the sender, send `data/contracts/pdf/ct-01.pdf` with the type **Contract**.
2. As the approver, approve it. Its price is now the rule.
3. As the sender, send `data/invoices/pdf/inv-12.pdf` (invoice 000819) as an **Invoice**, before any other invoice.
4. As the approver, approve it. It becomes a payable in the test ERP.
5. As the sender, send `data/invoices/pdf/inv-01.pdf` (invoice 000812) as an **Invoice**. It is stopped and waits for the reviewer.
6. As the reviewer, open it and read why.

**The checks** run in Docker. On Windows you need only Docker and Git Bash.

```bash
bash scripts/check.sh all
# or one of: lint backend flow web e2e attacks client data evals secrets
```
