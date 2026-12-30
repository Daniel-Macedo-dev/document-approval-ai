# A person confirms the columns of a sheet once

Status: accepted, not built yet

## Context and problem statement

Each supplier writes its delivery sheet in its own way. A sheet can have a column of ordered quantities beside the delivered ones. Taking the wrong column would count goods that never arrived.

## Considered options

- Let the model choose the columns of every sheet.
- Write one fixed template for each supplier.
- Let code propose the columns, and have a person confirm them once for each supplier and layout.

## Decision outcome

Code proposes, a person confirms once. A layout is known by the titles of its columns, so the same supplier with the same header is not asked again. The repository holds no measurement of the other two options.

What is built today:

- Code proposes the columns from the header ([`header.py`](../../backend/app/reading/header.py)) and reads the lines from them. No line and no quantity comes from a model.
- A table for confirmed layouts exists, and the checks use it. No quantity of a sheet counts before its columns are confirmed: the check of quantities cannot check, and the sheet waits for review.

What is not built:

- There is no screen to confirm the columns, and the API route for it answers "not built".

What was measured ([DATA.md](../DATA.md#delivery-sheets)): on the 15 test sheets, without a model, 45 of 45 column letters and 15 of 15 header rows are right, and no wrong one is given. These sheets were used to write the words that code knows, so the counts say nothing about a sheet of another form.

## Consequences

- The first sheet of each new layout waits for a person. Until the confirmation is built, every sheet waits.
- Under a layout that nobody tried, code can still propose a wrong quantity column, so the person who confirms has to check it against the sheet itself.
