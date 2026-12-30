# Test with recorded answers of the model

Status: accepted

## Context and problem statement

Tests must give the same result on every run, and the continuous integration has no video card for the local model. The tests still have to run the real code on answers that a real model gave.

## Considered options

- Call the real model in the tests.
- Write the answers of the model by hand.
- Record the real answers in files, and replay them.
- Record the HTTP calls with pytest-recording.

## Decision outcome

Record the real answers as files in `data/recordings`, as a file version of LangChain's cache. The key of a file holds the question, the model name and its options. With `MODEL_MODE=recorded`, the default, no model is called, and a question with no recording is a failed reading that reaches no model.

Hand-written answers are still used where a test needs an answer that the model did not give.

The command `bash scripts/check.sh evals` scores the recorded answers against the truth files and compares the result with [`evals/accepted.json`](../../evals/accepted.json), byte for byte except two fingerprints of the code ([EVALUATION.md](../EVALUATION.md)).

## Consequences

- The scoring runs with no model and no network.
- A change of prompt, model or document makes the recordings it touches useless: they must be made again on a machine with the model.
- A replay says what the code does with yesterday's answers. It says nothing about what the model would answer today.
- A change of code that moves no number on the measured documents passes, although it can read another document differently.
