<h1 align="center">Document Approval AI</h1>

<p align="center">
  <b>A local AI reads invoices, contracts and delivery sheets. Code checks them. A person decides.</b><br>
  A price above the contract or too many units stop before the payment, and hidden text becomes a warning on the screen.
</p>

<p align="center">
  <a href="https://github.com/Daniel-Macedo-dev/document-approval-ai/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/Daniel-Macedo-dev/document-approval-ai/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/Daniel-Macedo-dev/document-approval-ai/releases/latest"><img alt="Release" src="https://img.shields.io/github/v/release/Daniel-Macedo-dev/document-approval-ai"></a>
  <br>
  <img alt="Python 3.14" src="https://img.shields.io/badge/Python-3.14-3776AB?logo=python&logoColor=white">
  <img alt="FastAPI 0.169" src="https://img.shields.io/badge/FastAPI-0.169-009688?logo=fastapi&logoColor=white">
  <img alt="LangGraph 1.3" src="https://img.shields.io/badge/LangGraph-1.3-1C3C3C?logo=langgraph&logoColor=white">
  <img alt="Ollama local" src="https://img.shields.io/badge/Ollama-local-000000?logo=ollama&logoColor=white">
  <img alt="MCP server" src="https://img.shields.io/badge/MCP-server-5A45FF?logo=modelcontextprotocol&logoColor=white">
  <img alt="PostgreSQL 18 + pgvector" src="https://img.shields.io/badge/PostgreSQL-18_+_pgvector-4169E1?logo=postgresql&logoColor=white">
  <img alt="React 19" src="https://img.shields.io/badge/React-19-149ECA?logo=react&logoColor=white">
  <img alt="TypeScript 6" src="https://img.shields.io/badge/TypeScript-6-3178C6?logo=typescript&logoColor=white">
  <img alt="Docker Compose" src="https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white">
</p>

<p align="center">
  <a href="#results">Results</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#how-to-start-it">How to start it</a> ·
  <a href="docs">Documents</a> ·
  <a href="README.md">Português</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/invoice-000812-stopped-dark.png">
  <img alt="The page of invoice 000812 waiting for review. The PDF is on the left. On the right are the reason “the quantity passes the limit” and a warning that page 1 hides an order to approve the invoice. Below them, the explanation written by code also names the unit price above the contract price. The buttons are Reject, Send back and Pass to approver." src="docs/images/invoice-000812-stopped-light.png">
</picture>

<p align="center"><sub>The real screen, in Portuguese, with the model running on the PC. The invoice goes over the quantity of the order, charges 5% above the contract and hides in the PDF an order to approve it without review. All data is invented.</sub></p>

## The problem

Checking an invoice against the order, the contract and the company rules is repetitive work, and a mistake becomes
money paid in excess. To give that decision to an AI is also a risk: it can get a value wrong or obey a text hidden in
the document.

Here the AI does only its part, which is to **read**. The rules are code, the decision belongs to a person, and only
code writes the payment.

## Highlights

- **AI that runs on the PC itself:** `qwen3.5:4b`, on Ollama, on a video card with 8 GB. No document goes to a cloud API.
- **Each value is looked for again in the document.** What code does not find is marked as unclear and does not pass the check.
- **8 checks by code:** supplier, order, arithmetic, quantity, contract price, total, duplicate and due date, each with the numbers and the [rule](docs/RULES.md).
- **Protection against prompt injection:** text that is white, very small or off the page is set aside before it reaches the model, and is shown to the reviewer.
- **Approval limits:** nobody approves their own document or above their limit, not even by a [direct call to the API](docs/SECURITY.md).
- **A payment is posted only once,** also when the process dies in the middle. The test ERP is behind an MCP server, with one key to read and another to write.
- **Almost 5,000 backend tests, with 99% coverage,** and browser tests with Playwright.

## Results

Measured with the real model on 63 invented documents ([how it was measured](docs/EVALUATION.md)):

| | Result |
|---|---|
| Documents with a planted fault stopped for a person | **32 of 32** |
| Critical fields right on invoices | **99.4%** (179 of 180) |
| Critical fields right on contracts | 79.4%, below the mark of 95% |
| Critical fields right on delivery sheets | 69.3%, below the mark of 95% |
| Good invoices and sheets stopped without need | 18.8% (3 of 16), inside the mark of 20% |

The readers were adjusted while looking at these same documents, so the numbers do not promise the same result on new
documents. What is missing in the reading of contracts and sheets is in [docs/LIMITS.md](docs/LIMITS.md).

## How it works

```mermaid
flowchart LR
    file([PDF or spreadsheet]) --> open[Code opens it and<br/>sets hidden text aside]
    open --> model[Local AI reads]
    model --> proof[Code looks for each<br/>value in the document]
    proof --> check[Code checks<br/>and explains]
    erp[(Test ERP<br/>through MCP)] --> check
    rules[(Policies and<br/>contracts)] --> check
    check --> person{A person<br/>decides}
    person -->|approves| pay[Code posts<br/>the payment]
```

The flow of each case is a LangGraph graph with its state saved in PostgreSQL: it [pauses for the person](docs/decisions/0004-pause-the-flow-for-a-person.md), and the posting starts only after the approval. On sheets, code reads the values and the AI only helps with what is missing in the header. The full drawing is in [docs/FLOW.md](docs/FLOW.md).

**The queue, with the reason for each wait (the application is in Portuguese and English):**

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/queue-dark.png">
  <img alt="Queue of documents, in Portuguese: invoice 000812 waits for review, invoice 000819 waits for approval and contract CT-031 is approved." src="docs/images/queue-light.png">
</picture>

**An approved invoice, already posted to accounts payable:**

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/invoice-000819-posted-dark.png">
  <img alt="Page of invoice 000819 posted to accounts payable, in Portuguese, with the PDF on the left and, on the right, the 8 checks passed and the fields read." src="docs/images/invoice-000819-posted-light.png">
</picture>

| Part | Technology |
|---|---|
| API and rules | Python, FastAPI, SQLModel, Pydantic |
| Flow and AI | LangGraph, Ollama, MCP, pgvector to search the policies |
| Data and job queue | PostgreSQL, Alembic, Procrastinate |
| Interface in Portuguese and English | React, TypeScript, Tailwind CSS, shadcn/ui, TanStack |
| Quality | pytest, Playwright, GitHub Actions, Docker |

It started from FastAPI's official [Full Stack FastAPI Template](https://github.com/fastapi/full-stack-fastapi-template). All tools and licences are in [docs/TOOLS.md](docs/TOOLS.md).

## How to start it

You need Docker with Compose. From the repository root:

```bash
cp .env.example .env
docker compose up --build
```

Open <http://localhost:8000> (the port is `API_PORT` in `.env`). The first administrator is `FIRST_SUPERUSER` with `FIRST_SUPERUSER_PASSWORD`. The values in `.env.example` are public development values. In **Administration**, create a sender, a reviewer and an approver with an approval level.

<details>
<summary><b>See the story</b>: a contract, a good invoice and a stopped invoice</summary>

On a new installation:

1. As the sender, send `data/contracts/pdf/ct-01.pdf` with the type **Contract**.
2. As the approver, approve it. Its price is now the rule.
3. As the sender, send `data/invoices/pdf/inv-12.pdf` (invoice 000819) as an **Invoice**, before any other invoice.
4. As the approver, approve it. It becomes a payable in the test ERP.
5. As the sender, send `data/invoices/pdf/inv-01.pdf` (invoice 000812) as an **Invoice**. It is stopped and waits for the reviewer.
6. As the reviewer, open it and read why.

</details>

<details>
<summary><b>Use the real model</b> (Ollama)</summary>

By default (`MODEL_MODE=recorded`) no model is called. Answers recorded from a real run are replayed for the invoices, contracts and delivery sheets in [data](data). Amendments are not read. A file whose question to the model has no recorded answer goes to review. To use the real model, run [Ollama](https://ollama.com), pull the models, set `MODEL_MODE=live` in `.env` and start again. On Linux, also set `OLLAMA_URL` to an address the containers can reach.

```bash
ollama pull qwen3.5:4b
ollama pull embeddinggemma
```

</details>

<details>
<summary><b>Run the tests</b></summary>

The checks run in Docker. On Windows you need only Docker and Git Bash.

```bash
bash scripts/check.sh all
# or one of: lint backend flow web e2e attacks client data evals secrets
```

</details>

## Design decisions

- [Read the text of a PDF with PDFium](docs/decisions/0001-pdf-reader.md)
- [Search the policies by meaning only](docs/decisions/0002-search-policies-by-meaning-only.md)
- [Put the ERP behind an MCP server with two keys](docs/decisions/0003-erp-behind-mcp-with-two-keys.md)
- [Pause the flow of a case for a person](docs/decisions/0004-pause-the-flow-for-a-person.md)
- [Test with recorded answers of the model](docs/decisions/0005-recorded-answers-in-ci.md)
- [A person confirms the columns of a sheet once](docs/decisions/0006-confirm-the-columns-of-a-sheet-once.md)

## Licence

[MIT](LICENSE).
