# Put the ERP behind an MCP server with two keys

Status: accepted

## Context and problem statement

Writing a payable is the one action that moves money. It must happen only after a recorded decision, only once, and no model and no screen may reach it. The ERP here is a simulated one.

## Considered options

- The application reads and writes the ERP tables itself.
- An MCP server in front of the ERP, with one key.
- An MCP server with one key to read and another to write.

## Decision outcome

An MCP server with two keys. The ERP has its own database server and user, and the application has no password for it. The server refuses a tool unless the key allows it. In Compose, the write key is given only to the ERP server and to the worker, so the API that the screens call cannot write. Only code calls the write tool; the model never does.

Each payable has a write key made of the supplier's CNPJ and the invoice number, and the ERP table holds it as unique.

What was tested:

- A request to write a payable with no key, and one with the read key, change nothing (attacks S13a and S13b, [SECURITY.md](../SECURITY.md)).
- A worker killed right after the write, then started again, leaves one payable. The control run without the unique key leaves two ([`check_kill.py`](../../backend/tests/kill/check_kill.py), `bash scripts/check.sh flow`).

## Consequences

- The application has one way into the ERP, and it is narrow: a few named tools.
- A second run of the same step is safe, because the same write key returns the payable already written.
- If the ERP holds another payable under the same key, the case stays `posting`. A person must look at the ERP.
- If the ERP does not answer, no check that needs it passes.
