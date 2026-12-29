# Document Approval AI

A purchasing analyst sends a document, sees what it says and whether it agrees with the ERP, the contract and the policies, and the right person decides with the evidence on screen. A local model reads, fixed code checks, a person decides.

The application is being built. Today it takes **invoices in PDF** through that path. The planned design is in [docs/WORKING_PAGE.md](docs/WORKING_PAGE.md). The screens are in Portuguese and English.

## What works today

**Sender**

- Sends a PDF and states its type. Only invoices are read.
- Sees a queue of their own documents and their status.

**Everyone**

- Opens a document (a sender only their own): the values read, the original file with the places marked, and the result of each check with the numbers and the policy section behind it. Checks are made by code against a test ERP, approved contract prices and written [policies](docs/policies).
- Signs in (a session lasts 8 hours), changes their profile, password, language and light or dark theme.

**Reviewer**

- Sees every case. A case with a failed check, or one that could not be made, waits for review.
- Rejects, sends back or passes it to an approver, with a reason. **Only through the API so far**: `POST /api/v1/cases/{id}/decisions`, see <http://localhost:8000/docs>.

**Approver**

- Approves on the document page a case that waits for approval, within their money limit and never a document they sent. An approved invoice becomes a payable in the test ERP.
- Rejects or sends back such a case, with a reason, through the API only.

**Administrator**

- Creates, edits and switches off users, and sets their role, approval level and password.
- Deletes a user who has no history. Someone who has sent a document, decided a case or had an action refused cannot be deleted; switch them off instead.

## Not built yet

- Reading contracts, amendments and delivery sheets. A PDF sent as a contract or amendment is taken, and after about a minute goes to review with every check marked as not made. A delivery sheet is not taken: the upload refuses any file sent as one, a PDF too.
- Screen buttons to reject, send back and pass to an approver.
- The history of a case, the numbers page and the editing of policy limits.
- A written explanation of each case, and a screen for searching the policies.

## Start with Docker

You need Docker with Compose. From the repository root:

```bash
cp .env.example .env
docker compose up --build
```

Then open <http://localhost:8000> (the port is `API_PORT` in `.env`). The first administrator is `FIRST_SUPERUSER` with `FIRST_SUPERUSER_PASSWORD`; changing the password in `.env` later does not change an existing account. The values in `.env.example` are public development values: change them for any other use.

The administrator does not send or decide documents. In **Administration**, create a sender, a reviewer and an approver (level 1 or 2).

### The model

By default (`MODEL_MODE=recorded`) no model is called and none needs to be installed: answers recorded from a real run are replayed for the 30 invoices in [data/invoices/pdf](data/invoices/pdf). Any other invoice cannot be read and goes to review.

To read other files, run [Ollama](https://ollama.com) on your machine, pull the models, set `MODEL_MODE=live` in `.env` and start again:

```bash
ollama pull qwen3.5:4b
ollama pull embeddinggemma
```

The second one makes the vectors of the policy search at start. On Linux, set `OLLAMA_URL` to an address the containers can reach.

### A case that can be approved

A new installation has no approved contract, and contracts are not read yet, so every invoice waits for review and reaches an approver only if the reviewer passes it on. To see an invoice pass every check, add the invented contract of the test story, from the repository root in a second terminal (Git Bash on Windows, as PowerShell does not accept `<`):

```bash
docker compose exec -T backend python - < frontend/tests/seed_story.py
```

Then, before sending any other invoice, send `data/invoices/pdf/inv-12.pdf` as the sender. It waits for approval.

## How well it reads

On the 30 invented invoices of the test set, model `qwen3.5:4b`, the reader gets 178 of 180 critical fields (six per invoice: supplier name and CNPJ, order number, invoice number, issue date and total) right and no wrong value goes without a sign of doubt. The reader was repaired after its errors on these same 30, so this says nothing about an invoice nobody has tried. The details are in [docs/DATA.md](docs/DATA.md).

All data is invented. The documents were made by AI and checked by code and by a second AI family; no person labelled them.

## Run the checks

Every check runs in Docker. On Windows you need only Docker and Git Bash.

```bash
bash scripts/check.sh all
```

To run one check, replace `all` with `lint`, `backend`, `flow`, `web`, `e2e`, `client`, `data`, `evals` or `secrets`. `bash scripts/check.sh shots` saves pictures of the screens; it is not part of `all`.

## Origin and licence

This project started from FastAPI's official [Full Stack FastAPI Template](https://github.com/fastapi/full-stack-fastapi-template), under the MIT licence. See [LICENSE](LICENSE).
