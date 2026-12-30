# Search the policies by meaning only

Status: accepted

## Context and problem statement

The company policies are written in Portuguese. A question about them must find the passage that answers it, or say that there is none. An invented answer is worse than no answer.

## Considered options

- Search by meaning only: vectors in PostgreSQL with pgvector, made by the local `embeddinggemma`.
- Search by words, or by words and meaning together.
- A limit of closeness, below which the search says "not found".
- The `langchain-postgres` search.

## Decision outcome

Search by meaning only, with the project's own query. The search returns the five closest passages in force. Deciding whether one of them answers is a second step: the local model quotes a sentence, and code accepts it only if it stands word for word in one of the five.

What was measured ([DATA.md](../DATA.md#data-of-the-policy-search)), on 40 questions written by AI:

- Search: 30 of the 32 questions with an answer have a right passage among the five.
- Quote: 28 of those 32 get a right passage quoted. The mark was 29, so it was missed by one.
- All 8 questions with no answer get "not found".
- The limit of closeness was tried and removed: the closeness of questions with and without an answer overlaps, so no limit separates them.

The quote step was designed after the first measure of these 40, so they are no longer unseen questions.

Search by words was not measured. `langchain-postgres` was not used because its search can keep the first question ([issue 337](https://github.com/langchain-ai/langchain-postgres/issues/337), open when read).

## Consequences

- A passage returned by the search is not proof that the policies answer the question.
- The proof by code shows that the quoted sentence is in the passage, not that it answers.
- The stored vectors belong to one model. Changing the model means making them all again.
- No screen or API route uses the search yet. The checks cite fixed sections of the policies and do not depend on it.
