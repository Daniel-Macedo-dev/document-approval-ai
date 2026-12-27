# Data of the policy search

## The questions

`data/policy_questions.json` holds two lists. An AI wrote the questions. A second AI family checked the labels of the 40 in review: 37 were kept and 3 were corrected.

- `questions`: 40 questions that measure the search. 32 name the right passage or passages. 8 have no answer in the policies but are close to them in subject. Some share no important word with their passage, and some are whole spoken questions. The list was written and committed before the first run of the search.
- `calibration`: 22 questions used only to choose the limit of closeness. They are the 12 of the first trial of the model and 10 more with no answer. 11 have an answer and 11 have none.

### Labels corrected after the first run

No question text changed. Each of these 3 labels also accepted a passage that does not answer the question, and that passage was removed:

- P09 (a value written by hand on the supplier's document): POL-02 3.2 removed. It says that waiting documents are checked again after an order changes, not whether a note on a document changes anything. POL-02 3.1 stays.
- P13 (an invoice issued on the last day of the contract): POL-03 3.2 removed. It is about invoices outside the validity, not about whether the last day counts. POL-03 3.1 stays.
- P30 (who can approve an invoice of thirty thousand reais): POL-08 2.1 and 2.3 removed. They are about amounts up to R$ 10.000,00 and above the limit of level 2. POL-08 2.2 stays.

The totals over the 40 did not change. P30 now finds its right passage in the second place instead of the first, with closeness 0.4655.

## The limit of closeness

A passage is returned only if its closeness to the question is at least `POLICY_MIN_CLOSENESS`, which is 0.455. Closeness is 1 minus the cosine distance.

The limit was chosen from the `calibration` list only. A question is right when one with an answer returns a right passage, or one with no answer returns nothing. Both kinds of error count the same, as in the two marks over the 40.

- Limits above 0.4485 and up to 0.4636 get the most questions right: 18 of 22. 0.455 is about the middle of that range.
- No limit can get more than 21 right: the right passage of one question (T09) is not among the first 5, and only those can be returned.
- Below the range, refusals are lost and no real answer is won back until 0.3838. There one real answer returns, and five more questions with no answer get passages.
- Above the range, real answers are lost first. The first extra refusal, above 0.5042, costs two real answers. The next one, above 0.5954, costs three more.

The closeness of questions with and without an answer overlaps. No limit separates them, so some errors remain.

## The saved vectors

`data/recordings/policies/vectors.json` holds the name of the model and one vector for each policy passage and each question of both lists. The key is the exact text given to the model, with its prompt. The value is 768 little-endian 16-bit floats in base64.

The measure (`backend/tests/policies/test_measure.py`) reads this file, so it needs no model.

Record the file again after a change to a passage, a question, a prompt or the model. Run this from `backend/`, in the backend's Python environment, with a running Ollama that has the model:

```bash
python scripts/record_policy_vectors.py
```

## The result over the 40

At 0.455, the marks are **not met**:

| Questions | Right | Mark |
|---|---|---|
| With an answer: a right passage in the first 5 | 21 of 32 | 29 |
| With no answer: nothing returned | 2 of 8 | 7 |

The two tests of the marks are recorded as expected failures, and another test stops the result from getting worse. A passage returned by this search is therefore not proof that the policies answer the question, and anything that cites it must not treat it as such.

- Missed: P04, P05, P07, P09, P11, P12, P15, P16, P19, P31, P32.
- Answered with no answer: N01, N02, N03, N04, N05, N07.
- With no limit, 30 of 32 find a right passage in the first 5 (all but P11 and P19), and none of the 8 is refused.

No single limit meets both marks: the closeness of the two kinds overlaps too much. `pytest` prints the closeness of every question.

## Running with Docker Compose

`compose.yml` does not pass `OLLAMA_URL`, `EMBEDDING_MODEL` or `POLICY_MIN_CLOSENESS` to the containers, so they use the defaults of the settings. On Linux, `host.docker.internal` needs its own setting.
