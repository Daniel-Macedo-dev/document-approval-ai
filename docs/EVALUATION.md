# Evaluation

## The command

From the repository root:

```bash
bash scripts/check.sh evals
```

It scores the saved model answers of the documents against their truth files. It calls no model and its container has no network. It exits with 0 only when every measured pass line is met and there is no problem, and with 1 otherwise. It runs [Inspect AI](https://inspect.aisi.org.uk/) with one sample for each document and a scorer that compares by code.

## The pass lines

[`evals/pass_lines.json`](../evals/pass_lines.json) is the only place of the pass lines. It lists the kinds of documents and the lines that are not of one kind, each with a `measured` flag. The statuses of a line are:

- `met` or `missed`: a measured line with a mark;
- `published`: a measured line with no mark;
- `not measured`: nothing was measured, so it never counts as passed.

A mark is `at_least_percent`, `at_least` (with `of`, the number that must have been counted), `at_most` or `at_most_percent`. They are compared as whole numbers, so nothing is rounded up to a mark.

A line is never met about less than it should measure:

- each measured kind says how many `documents` it has. With more or fewer, or with one that is not in [`data/reference/arrival.json`](../data/reference/arrival.json), the missing and the unlisted ones are named and the command fails. A kind that the command measures and the pass lines do not list is named too;
- with any of these, or a problem in a document, no line of that kind is met;
- a key of a line that is not known, such as a misspelled mark, is named, the line is `missed` and the command fails.

With 30 documents there are 180 critical fields, so one wrong critical value still meets 95%. A met line is not a promise that no value is wrong: read the misses.

## The measures

- **Critical fields of an invoice:** supplier name and CNPJ, order number, invoice number, issue date and total.
- **Fields that a check uses:** every field but the supplier name and the descriptions.
- **All fields:** also the supplier name and the descriptions.
- **Wrong values with no sign of doubt:** listed one by one. Which check stops each one is not measured yet.
- **Seconds:** the median and the slowest 5% (95th percentile, nearest rank) of the model time saved with each answer. It is not the time of this run.

## The words

- **Right:** `found`, with the value and page of the truth file, or `missing` where the truth file has none.
- **Unclear:** the reading shows the value as doubtful, for a person to look at. It is not right.
- **Silent:** a value that is wrong, or left out, with no sign of doubt.
- **Problem:** something that is not a reading of a saved answer, such as a missing or damaged answer, truth file or PDF, or an unknown status or field state. It is named with its document, all fields of that document count as unclear, and the command fails.

A saved answer that was cut or does not match the schema is a normal reading with nothing right, not a problem.

## The result

`evals/out/result.json` holds the documents scored, every pass line with its status, the counts and the misses behind them, and the problems. The same answers give the same bytes. A run that is stopped leaves no result file. The Inspect log is in `evals/out/log`.

## A new type of document

1. Add one entry to `KINDS` in `evals/evaluate.py`: how to list its documents, how to measure one and its folder in `arrival.json`.
2. Add its lines and its number of `documents` to `evals/pass_lines.json` and mark them as measured.

## Not measured yet

- contracts and delivery sheets;
- documents with a planted fault sent on as consistent;
- good documents sent to a person without need;
- the check that stops each wrong value;
- the policy questions, the quoted text and the numbers of the explanation.
