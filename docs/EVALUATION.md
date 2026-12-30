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
- `not measured`: nothing was measured, so it never counts as passed;
- `none measured`: only for the wrong values with no sign of doubt, when there is no such value. The line has no number and it does not say that the reading has no error.

A mark is `at_least_percent`, `at_least` (with `of`, the number that must have been counted), `at_most` or `at_most_percent`. They are compared as whole numbers, so nothing is rounded up to a mark.

A line is never met about less than it should measure:

- each measured kind says how many `documents` it has. With more or fewer, with one that is not in [`data/reference/arrival.json`](../data/reference/arrival.json), or with one that `arrival.json` names and that is not measured, the missing and the unlisted ones are named and the command fails. A kind that the command measures and the pass lines do not list is named too;
- with any of these, or a problem in a document, no line of that kind is met, and no line that is not of one kind;
- a key of a line that is not known, such as a misspelled mark, is named, the line is `missed` and the command fails;
- the wrong values with no sign of doubt and the seconds are only published. A mark or an `of` on one of them is not compared, so the line is `missed`, the summary says so and the command fails.

With 30 documents there are 180 critical fields, so one wrong critical value still meets 95%. A met line is not a promise that no value is wrong: read the misses.

No misses is not proof of no errors. With zero misses, at 95% confidence, 0 of 20 can still hide an error rate of about 14% and 0 of 60 about 5%.

## The measures

- **Critical fields of an invoice:** supplier name and CNPJ, order number, invoice number, issue date and total.
- **Fields that a check uses:** every field but the supplier name and the descriptions.
- **All fields:** also the supplier name and the descriptions.
- **Wrong values with no sign of doubt:** listed one by one, each with the checks that stop it before an approval. See [The check that stops a wrong value](#the-check-that-stops-a-wrong-value).
- **Seconds:** the median and the slowest 5% (95th percentile, nearest rank) of the model time saved with each answer. It is not the time of this run.
- **Documents with a planted fault sent on as consistent:** of the documents whose truth file has a planted fault, those that the checks send on to approval. Each one is named with its faults.
- **Good documents sent to a person without need:** of the documents with no planted fault, those not sent on. Each one is named with the checks that did not pass, with the status of its reading when it did not finish, or with its problems.

## Where a document goes

The reading of a document is the one the product makes from the saved answer. Its own truth file gives its type, says whether it has a planted fault and what a correct reading gives. Only the type is used to run the checks that send it. The second run that names [the check that stops a wrong value](#the-check-that-stops-a-wrong-value) also uses the truth of that one field.

- The documents before it are those of `data/reference/arrival.json`, with their truth files and the statuses listed there.
- The supplier, the order, the receipts and the payables are asked for with the values of the reading, as the product asks the ERP, and answered from `data/reference`. The payables are those of the earlier invoices that are `posted`.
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
- **Problem:** something that is not a reading of a saved answer, such as a missing or damaged answer, truth file or PDF, an unknown status or field state, checks that could not run, or a truth file whose `planted_faults` and `expected_route` disagree (there are faults exactly when the route is `waiting_review`). It is named with its document, all fields of that document count as unclear, and the command fails. Such a document is never consistent and never right, and a good one is also a miss. If its truth file cannot be read, or disagrees with itself in this way, it is not known whether it has a fault, so it is in neither count of documents.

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
| `prompts` | the rules, the question, the prompt version and the schema of the answer | yes |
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

The counts of [`evals/accepted.json`](../evals/accepted.json): 30 invented invoices, the local model `qwen3.5:4b`, saved answers.

These are the counts for version 1.0. In the story of the test data, invoice 000812 is `inv-01` and invoice 000819 is `inv-12`.

| Measure | Result |
|---|---|
| Critical fields right | 179 of 180 (99.4%) |
| Fields that a check uses, right | 762 of 777 (98.0%) |
| All fields right | 919 of 937 (98.0%) |
| Wrong values with no sign of doubt | none measured (0) |
| Invoices with a planted fault sent on as consistent | 0 of 20 |
| Good invoices sent to a person without need | 1 of 10 (`inv-13`) |
| Model seconds per invoice, median and slowest 5% | 3.420 and 34.283 |
| Contracts and delivery sheets | not measured |

What these counts do not prove:

- The reader was repaired after its errors on these same 30, see [DATA.md](DATA.md#the-measure). The counts say nothing about an invoice nobody has tried.
- The command runs the checks, not the whole path: it has no database, job or ERP server. Contract prices come from `data/reference/contract_terms.json`, not from contracts that the product read.
- The documents were made by AI and checked by code and by a second AI family. No person labelled them.
- The model ran on a video card with 8 GB, on a machine that was also doing other work, so the seconds are not comparable with other measures.

## A new type of document

1. Add one entry to `KINDS` in `evals/evaluate.py`: how to list its documents, how to measure one and its folder in `arrival.json`.
2. Add its lines and its number of `documents` to `evals/pass_lines.json` and mark them as measured.
3. Teach `evals/route.py` to send it: today it gathers the facts of an invoice only.

## Not measured yet

- contracts and delivery sheets;
- the policy questions, the quoted text and the numbers of the explanation.
