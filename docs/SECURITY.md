# Security checks

What the screen does not allow, a person or a program must not be able to do by a direct call either.

```bash
bash scripts/check.sh attacks
```

It starts the services on an empty database, with recorded model answers, and calls the backend over HTTP and the ERP server over MCP from outside. It prints one line for each attack (number, case, what was tried, what was expected, what happened) and exits with 0 only if every attack was refused and changed nothing.

## Attacks

| Case | What is tried |
|---|---|
| S7 | a sender, a reviewer and an approver change an approval limit |
| S8a | a sender approves their own document, also after being made an approver |
| S8b | an approver approves an invoice above their limit |
| S13a | the ERP is asked to write a payable with no key |
| S13b | the ERP is asked to write a payable with the read key |

Each forbidden request is sent twice. Each has a control, the same request without what forbids it, which works: so the request was good, and only the missing permission stopped it.

## What "nothing changes" means

Compared with before the attack:

- every case has the same status, the same checks and the same amount to pay;
- no row is new or changed in the decisions, the policies and their limits, the users or the payables of the ERP.

A refusal may add a row to `denied_attempt`: it is the record of the attempt, not a change.

## Limits and approvals

- The level 2 limit is the ceiling for everyone: no approver approves an invoice above it, and no reviewer passes one on, also when it is set below the level 1 limit.
- A change of an approval limit, or of the account of the person deciding, waits until an approval or a pass to an approver that is in progress is saved or refused.

## Not covered yet

The cases S9 and S10, and documents made to mislead the reading.
