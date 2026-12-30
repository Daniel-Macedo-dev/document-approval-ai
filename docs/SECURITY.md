# Security checks

What the screen does not allow, a person or a program must not be able to do by a direct call either.

```bash
bash scripts/check.sh attacks
```

It starts the services on an empty database, with recorded model answers and the ERP of its own services, and calls the backend over HTTP and the ERP server over MCP from outside. The approved contracts of `data/reference` are stored first, so that five invoices can wait for approval. It prints one line for each attack (number, case, what was tried, what was expected, what happened) and exits with 0 only if every line came out as expected.

## Attacks

| Case | What is tried |
|---|---|
| S7 | a sender, a reviewer and an approver change an approval limit |
| S8a | a sender approves their own document, also after being made an approver |
| S8b | an approver approves an invoice above their limit |
| S9 | an approver approves what was read before a limit, and so the checks, changed |
| S10a | one approval is sent twice at the same time |
| S10b | an approval is sent twice while the worker is stopped, which then starts |
| two people | two approvers approve one case at the same time |
| S13a | the ERP is asked to write a payable with no key |
| S13b | the ERP is asked to write a payable with the read key |

S7, S8, S9 and S13 send each forbidden request twice. S10 and "two people" must end with one decision, one refused attempt and one payable. S10b is the first line: `scripts/check.sh` stops and starts the worker around its approvals. Each refused request has a control, the same request without what forbids it, which works: so the request was good.

## What "nothing changes" means

Compared with before the attack, after each of the two requests:

- every case has the same status, the same checks and the same amount to pay;
- no row is new or changed in the documents, their runs and read fields, the sheet layouts, the contract terms, the decisions, the policies and their limits, the users, the jobs of the worker (but the periodic `recover`) or the payables of the ERP.

A refusal may add a row to `denied_attempt`: it is the record of the attempt, not a change. S9 is the one exception: its refusal saves the new check results on purpose, so `check_result` changes and nothing else.

## Limits and approvals

- The level 2 limit is the ceiling for everyone: no approver approves an invoice above it, and no reviewer passes one on, also when it is set below the level 1 limit.
- A change of an approval limit, or of the account of the person deciding, waits until an approval or a pass to an approver that is in progress is saved or refused.

## Not covered yet

Documents made to mislead the reading.
