# The flow of a case

This picture is made by LangGraph from the real graph in [`backend/app/flow/graph.py`](../backend/app/flow/graph.py). It is the output of `build(None).get_graph().draw_mermaid()`, copied unchanged. Nobody drew it by hand, so make it again after the graph changes.

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	read(read)
	check(check)
	explain(explain)
	wait(wait)
	post(post)
	__end__([<p>__end__</p>]):::last
	__start__ -.-> post;
	__start__ -.-> read;
	check --> explain;
	explain --> wait;
	read --> check;
	post --> __end__;
	wait --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

## The steps

| Step | What happens |
|---|---|
| `read` | Code reads the file. The local model is asked for the values that code cannot find (see the diagram in the [README](../README.md#how-it-is-built)). The values are stored as a new run of the case. |
| `check` | Code gathers the facts from the ERP and the database, runs the checks of the document type and gives the case its route: `waiting_approval` only when the reading finished and every check passed, else `waiting_review`. |
| `explain` | Code writes why the case waits, from the checks that did not pass, and a guard drops a text that it cannot prove. The API returns this text, and the page of a case shows it while the case waits. A version written by the model exists and is off by default. |
| `wait` | LangGraph `interrupt()`: the graph stops here until a person decides. A case that is already rejected or sent back ends without stopping. |
| `post` | For an invoice only: writes the payable to the ERP, then marks the case `posted`. |

## Where a run starts

The graph has two entries. It starts at `post` when the case is `approved` or `posting`, else at `read`. So there is no arrow from `wait` to `post`: an approval queues a new job, and that job starts at `post`. A rejection or a send-back resumes the paused graph, which ends.

The jobs are in [`backend/app/flow/tasks.py`](../backend/app/flow/tasks.py). Procrastinate runs them inside PostgreSQL, one at a time for a case. LangGraph keeps its checkpoint in the same database. A step that was cut off runs again, so each step first looks at what is already stored. A case whose job keeps failing is handed to a person, unless it is already approved: an approved case never goes back.
