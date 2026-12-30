# Pause the flow of a case for a person

Status: accepted

## Context and problem statement

A case stops until a person decides, which can take days. No process may wait in memory for that long. A worker can die at any moment, also between a decision and the write to the ERP, and nothing may be lost or done twice.

## Considered options

- A LangGraph graph that pauses with `interrupt()`, its checkpoint in PostgreSQL, run by Procrastinate jobs.
- Only a status column, with jobs that move it and no graph.
- A job queue that needs one more service, such as Celery.

## Decision outcome

The LangGraph graph with a pause ([FLOW.md](../FLOW.md)), and Procrastinate, which keeps its queue in the same PostgreSQL. So there is no extra service.

The status of the case is the truth, not the checkpoint: where a run starts is read from the status, because a late worker can leave a checkpoint that is not the pause. An approved invoice starts a new run at the step `post`.

What was tested:

- A worker killed while a case waits: after the approval and a restart, the case is posted with one payable ([`check_kill.py`](../../backend/tests/kill/check_kill.py)).
- One approval sent twice at the same time, and two approvers approving at the same time: one decision, one refused attempt and one payable ([SECURITY.md](../SECURITY.md)).

## Consequences

- Each step must be safe to run again: it looks at what is stored before it acts.
- There are two records of where a case is, the status and the checkpoint. A job every few seconds finds cases that lost their job and queues them again.
- A case whose job keeps failing goes to a person, unless it is already approved.
