# Evaluation

## The command

From the repository root:

```bash
bash scripts/check.sh evals
```

It scores the saved model answers of the documents against their truth files, and what the checks of the product do with those readings. It calls no model and its container has no network. It exits with 0 only when no line is missed, there is no problem and the result agrees with the [accepted one](#the-accepted-result), and with 1 otherwise. It runs [Inspect AI](https://inspect.aisi.org.uk/) with one sample for each document and a scorer that compares by code.

## The pass lines

[`evals/pass_lines.json`](../evals/pass_lines.json) is the only place of the pass lines. It lists the kinds of documents and the lines that are not of one kind, each with a `measured` flag. The statuses of a line are:

- `met` or `missed`: a measured line with a mark;
- `published`: a measured line with no mark;
- `not measured`: a line that is not measured, so it never counts as passed. A line of a kind, measured or not, still shows its numbers;
- `none measured`: only for the wrong values with no sign of doubt, when there is no such value. The line has no number and it does not say that the reading has no error.

A mark is `at_least_percent`, `at_least` (with `of`, the number that must have been counted), `at_most` or `at_most_percent`. They are compared as whole numbers, so nothing is rounded up to a mark. The result holds the marks of each line under `marks`, measured or not, so a loosened mark differs from the [accepted result](#the-accepted-result).

A key that stands twice in one object of `pass_lines.json` is refused: the command names it, exits with 1 and leaves no result.

A line is never met about less than it should measure:

- each measured kind says how many `documents` it has. With more or fewer, with one that is not in [`data/reference/arrival.json`](../data/reference/arrival.json), or with one that `arrival.json` names and that is not measured, the missing and the unlisted ones are named and the command fails. A kind that the command measures and the pass lines do not list is named too;
- with any of these, or a problem in a document, no line of that kind is met, and no line that is not of one kind;
- a key of a line that is not known, such as a misspelled mark, is named, the line is `missed` and the command fails;
- the wrong values with no sign of doubt and the seconds are only published. A mark or an `of` on one of them is not compared, so the line is `missed`, the summary says so and the command fails.

With 30 documents there are 180 critical fields, so one wrong critical value still meets 95%. A met line is not a promise that no value is wrong: read the misses.

No misses is not proof of no errors. With zero misses, at 95% confidence, 0 of 20 can still hide an error rate of about 14%, 0 of 29 about 10% and 0 of 63 about 5%.

## The measures

- **Critical fields of an invoice:** supplier name and CNPJ, order number, invoice number, issue date and total.
- **Fields that a check uses:** every field but the supplier name and the descriptions.
- **All fields:** also the supplier name and the descriptions.
- **Wrong values with no sign of doubt:** listed one by one, each with the checks that stop it before an approval. See [The check that stops a wrong value](#the-check-that-stops-a-wrong-value).
- **Seconds:** the median and the slowest 5% (95th percentile, nearest rank) of the model time saved with each answer. It is not the time of this run.
- **Documents with a planted fault that were stopped for a person:** of the documents whose truth file has a planted fault, those that the checks do not send on to approval. The mark allows none to be sent on. Each one that is sent on is named with its faults. A document whose only planted fault is `hidden_text` and whose expected route is `waiting_approval` counts as one with no planted fault, as hidden text changes no check.
- **Good documents sent to a person without need:** of the documents with no planted fault, those not sent on. Each one is named with the checks that did not pass, with the status of its reading when it did not finish, or with its problems.

## Contracts and delivery sheets

They are scored from the saved answers like the invoices.

The delivery sheets after a person confirms their columns (`sheet`) are a measured kind. A line of it counts when it is marked as measured: all fields and the documents with a planted fault. Its other lines keep their numbers with the status `not measured`, because they miss their mark or have none.

The contracts (`contract`) and the sheets as they arrive (`sheet_as_it_arrives`) are kinds that are not measured. Their numbers are computed, printed and written to the result with the status `not measured`, and they never change the exit code by themselves. The same holds for their problems, a wrong number of documents included: they are listed in the result under their kind, not with the problems that fail the run. A mistake in `pass_lines.json`, such as an unknown key, still fails. Their misses are in the result file and are not printed. A change of their numbers still differs from the accepted result.

The lines that are not of one kind count the measured kinds only: the invoices and the sheets with confirmed columns.

| Kind | What is scored |
|---|---|
| `contract` | the contracts and amendments of `data/contracts` |
| `sheet` | the delivery sheets after a person confirms the columns: what the pass lines count |
| `sheet_as_it_arrives` | the same sheets as the reading gives them before that, published beside with no mark |

**Contracts.** The reader is the one of the product, and every field of the truth file is scored. It does not read the clause of a price line yet, so each clause counts as not right. The critical fields are the number, supplier name and CNPJ, recipient CNPJ, validity dates, payment term and the unit price of each line. No code reads an amendment yet: it is a problem of the document, and all its fields count as not right.

**Delivery sheets.** `sheet` takes the fields above the table from the reading of the file as it arrives, which may ask the model, in one call, for those that code leaves missing (supplier name, sheet number, order number, delivery date), and the lines from the columns of the truth file. The checks are told that the columns were confirmed. `sheet_as_it_arrives` takes the reading as it is, which can be `model_error`, and the checks are told that the columns were not confirmed. As in the product, they then get no line of the sheet, so K4 answers `cannot_check`. The fields are still scored as read. The critical fields are the supplier name and CNPJ, order number, sheet number and delivery date.

Each of the 15 sheets has a saved answer for this call.

The seconds count only the calls whose answer was saved. A document with none gives no time.

## Where a document goes

The reading of a document is the one the product makes from the saved answer. Its own truth file gives its type, says whether it has a planted fault and what a correct reading gives. Only the type is used to run the checks that send it. The second run that names [the check that stops a wrong value](#the-check-that-stops-a-wrong-value) also uses the truth of that one field.

- The documents before it are those of `data/reference/arrival.json`, with their truth files and the statuses listed there.
- The supplier, the order, the receipts and the payables are asked for with the values of the reading, as the product asks the ERP, and answered from `data/reference`. A delivery sheet with no CNPJ asks for its supplier by name. Payables are asked for an invoice only, and are those of the earlier invoices that are `posted`.
- The contract terms are those of the supplier found.
- The checks of the product run on all of this. As in the product, a document is consistent only when its reading finished and every check of its type passes.

This runs the checks and not the whole path of the product: there is no database, job or ERP server here. The path has its own tests.

## The check that stops a wrong value

For each wrong value, the checks run a second time with only that field corrected: it gets the value and page of the truth file, or it is removed when the truth file has no such field. A check stops the value when, with the value as read, it does not pass, and the correction removes at least one of its objections. An objection is the reason of a finding, and each one is counted: a check that still fails for another reason, or on another line, is named too.

The result and the printed summary give the names of these checks, or `none`. `none` means that no check objects to that value: the value alone would not keep the document from an approval. It does not say whether the document goes to a person for another reason. Each value is corrected alone, so when two wrong values are behind one same objection, both can say `none` although the check stops the document.

## The words

- **Right:** `found`, with the value and page of the truth file, or `missing` where the truth file has none.
- **Unclear:** the reading shows the value as doubtful, for a person to look at. It is not right.
- **Silent:** a value that is wrong, or left out, with no sign of doubt.
- **Problem:** something that is not a reading of a saved answer, such as a missing or damaged answer, truth file, PDF or workbook, an unknown status or field state, checks that could not run, or a truth file whose `planted_faults` and `expected_route` disagree (there are faults exactly when the route is `waiting_review`, a lone `hidden_text` aside). It is named with its document, all fields of that document count as unclear, and the command fails (see [Contracts and delivery sheets](#contracts-and-delivery-sheets) for the kinds that are not measured). Such a document is never consistent and never right, and a good one is also a miss. If its truth file cannot be read, or disagrees with itself in this way, it is not known whether it has a fault, so it is in neither count of documents.

A saved answer that was cut or does not match the schema is a normal reading with nothing right, not a problem.

## The result

`evals/out/result.json` holds the documents scored, every pass line with its status, the counts and the misses behind them, the problems and the fingerprints. The same tree gives the same bytes. A run that is stopped leaves no result file. The Inspect log is in `evals/out/log`.

## The accepted result

[`evals/accepted.json`](../evals/accepted.json) is the last accepted result: a byte for byte copy of a `result.json`, committed. After it writes the result, the command compares the two. **Every difference fails, except in the two fingerprints of the code**, also when the new numbers are better or every pass line is met: a change of a count, a status, a named miss or a problem is always seen and accepted by a person. A file that is missing or cannot be read fails too, and so does one that was reformatted, that was edited by hand anywhere but in those two fingerprints, or that lacks one of them.

Each difference is printed on one line, with its path in the result and both values, so that it names the changed part, the worse line and the document:

```text
not the accepted result: kinds.invoice.lines.critical_fields.right: 178 -> 177
```

The fingerprints are SHA-256 digests of what a result comes from:

| Fingerprint | Of what | Compared |
|---|---|---|
| `prompts` | the rules, the question, the prompt version and the schema of the answer, for invoices, contracts and the call of a delivery sheet | yes |
| `model` | the model name and its options | yes |
| `reading_code` | `backend/app/reading` and `backend/app/truth.py` | no |
| `check_code` | `backend/app/checks`, `flow/facts.py`, `flow/store.py`, `statuses.py` and `initial_data.py` | no |
| `policy_text` | `docs/policies` | yes |
| `documents` | one for each document of `arrival.json` and each invoice (its PDF or workbook and its truth file), and one for each file of `data/reference` | yes |

A digest of files covers their names and contents, so a renamed, added or removed file changes it. A compared fingerprint that differs is named and the command fails, even when no number moves.

The two fingerprints of the code are in the result for information only. A change of code that makes the score worse shows in the numbers, and Git already names a change of code. The limit: **a change of code that moves no number on the measured documents passes**, although it can read or check another document differently. In `accepted.json` these two are those of the accepted run, so they can be older than the code.

A change of code that moves no number needs no new accepted result. To accept a new result:

1. run `bash scripts/check.sh evals`;
2. read the differences that it prints, and make sure that each one is expected;
3. copy `evals/out/result.json` to `evals/accepted.json`;
4. commit it together with the change that caused it.

The command never writes `evals/accepted.json`.

## The result today

The counts of [`evals/accepted.json`](../evals/accepted.json), for the 63 labelled documents: 30 invoices, 18 contracts and amendments, and 15 delivery sheets.

**The pass.** The answers of all documents were recorded in one pass on 30 December 2026: 60 calls for 58 documents (the 5 amendments are not read, so they ask nothing), none without an answer. Model `qwen3.5:4b` in Ollama 0.40.26, temperature 0, seed 42, context of 12288 tokens, all layers on an NVIDIA GeForce RTX 3070 with 8 GB; AMD Ryzen 7 5800X3D, 32 GB of RAM, Windows 11. The machine was not reserved for the pass and what else ran on it was not recorded, so the seconds are not comparable with other measures.

### The lines that decide

| Measure | Result |
|---|---|
| Documents with a planted fault that were stopped for a person (invoices and sheets) | 29 of 29 (100%), so none sent on: met |
| Good documents sent to a person without need (invoices and sheets) | 3 of 16 (18.8%): met, at most 20% |

The contracts are not in these two lines. Their 3 documents with a planted fault were stopped too (3 of 3), so over all kinds 32 of 32 were stopped.

### Each kind

| Measure | Invoices (30) | Sheets, columns confirmed (15) | Contracts and amendments (18) |
|---|---|---|---|
| Critical fields right | 179 of 180 (99.4%) | 52 of 75 (69.3%), mark 95% **missed** | 189 of 238 (79.4%), mark 95% **missed** |
| Fields that a check uses, right | 762 of 777 (98.0%) | 171 of 196 (87.2%) | 273 of 442 (61.7%) |
| All fields right | 919 of 937 (98.0%) | 254 of 279 (91.0%) | 386 of 572 (67.4%), mark 90% **missed** |
| Values wrong or left out with no sign of doubt | none measured | 15, all left out | none measured |
| Documents with a planted fault stopped for a person | 20 of 20 | 9 of 9 | 3 of 3 |
| Good documents sent to a person without need | 1 of 10 (10%) | 2 of 6 (33.3%), mark 20% **missed** | 7 of 15 (46.7%), mark 20% **missed** |
| Model seconds per document, median and slowest 5% | 3.642 and 32.490 | 0.407 and 0.638 | 3.174 and 24.978 (13 contracts) |

The sheets as they arrive, before a person confirms the columns, have the same field counts. Their lines do not reach the checks, so K4 cannot run: 9 of 9 faulty sheets are stopped and 0 of 6 good ones go on.

### Why the marked lines of sheets and contracts are missed

They were measured and missed.

- **Sheets, critical fields.** The 23 misses are 13 supplier CNPJ, 5 sheet numbers and 5 order numbers. No code reads the CNPJ on a sheet: the supplier is found by name. The number (`ent-02`, `ent-04`, `ent-08`, `ent-09`, `ent-14`) or the order (`ent-02`, `ent-04`, `ent-08`, `ent-10`, `ent-14`) stands inside a sentence of a cell, or otherwise where the product does not take it: it stays `unclear` and a person decides. 52 of 75 is the most these sheets can give with a right answer of the model to every question.
- **Sheets, all fields.** 254 of 279 meets its mark and is also the ceiling: besides the 23 above, the CNPJ of the buyer is not read on 2 sheets.
- **Sheets, the 15 values left out.** 13 supplier CNPJ and 2 buyer CNPJ. None is a wrong value shown as right. No check objects to their absence.
- **Sheets, good ones held.** `ent-02` and `ent-04`, both by the unclear order number (K2, K4, K7).
- **Contracts, critical fields.** 47 of the 49 misses are in the 5 amendments, which no code reads yet. The other 2 are the payment term of `ct-03` and `ct-12`, which also hold these two documents (K8).
- **Contracts, all fields.** 112 of the 186 misses are the clause of a price line, which is not read yet; the other 74 are the fields of the amendments, besides the 2 payment terms.
- **Contracts, good ones held.** The 5 amendments and `ct-03` and `ct-12`.

### What these counts do not prove

- All documents are fictitious, made by our own generator. Their labels were made by AI and checked by a second AI family. No person labelled them.
- The readers were written and repaired while looking at these same documents, see [DATA.md](DATA.md#the-measure). The counts say nothing about a document nobody has tried.
- The command runs the checks, not the whole path: it has no database, job or ERP server. Contract prices come from `data/reference/contract_terms.json`, not from contracts that the product read.
- The model answered a single time for each question. Another pass, model or machine can give other answers.
- The policy questions and the explanation by the model are not measured.

## A new type of document

1. Add one entry to `KINDS` in `evals/evaluate.py`: how to list its documents, how to measure one and its folder in `arrival.json`.
2. Add its lines and its number of `documents` to `evals/pass_lines.json` and mark them as measured.
3. Make sure that `evals/route.py` gathers the facts that its checks need.

## Not measured yet

- contracts and sheets as they arrive: their numbers are [published](#contracts-and-delivery-sheets) and hold no pass line;
- amendments and the clause of a price line: the product does not read them, and they count as not right;
- the policy questions, the quoted text and the numbers of the explanation.
