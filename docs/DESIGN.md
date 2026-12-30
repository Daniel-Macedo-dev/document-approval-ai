# Design

People come here to decide whether a document can be paid. The screen serves the document and its checks; everything around them stays quiet.

## Structure

- One slim bar (48px), no sidebar: a document and its evidence need the whole width. It holds the product name (the mark alone on a phone), the sections the person's role may open, language, theme and the person's menu.
- There are only three sections (Queue, Metrics, Administration). A section appears in the bar when its screen exists, as one line in `TopBar.tsx`.
- Content uses the full width, with no footer. A screen starts with its title and, at the right, its main action.
- On a phone, a table row becomes a block. Nothing scrolls sideways.

## Tokens

Defined for light and dark in `frontend/src/index.css`. The theme starts dark; a person may pick light, dark or the system's.

| Token | Role |
|---|---|
| `background`, `foreground` | page and text; neutral, without tint |
| `card`, `popover` | surfaces above the page |
| `muted`, `secondary`, `accent` | quiet fills and hover |
| `muted-foreground` | secondary text |
| `border`, `input` | dividers; the edge of a field, which is stronger |
| `primary`, `ring` | the one accent, ink blue: main action, current section, focus |
| `destructive` | neutral: an error or a removal is told by its icon and words |
| `pass`, `fail`, `unchecked` (each with `-surface`) | check results, and nothing else |

## Type and spacing

- The system sans serif: fast, and at home beside the documents. Body 14px, section title 16px, page title 20px, both semibold. Sentence case, no all capitals.
- Money and quantities use tabular figures, aligned right. Money is in reais, Brazilian format (`R$ 1.840,00`). Dates are `15/01/2027` in Portuguese and `Jan 15, 2027` in English.
- Steps of 4px. Page padding is 16px on a phone and 24px from 768px; 24px between sections, 16px or 8px inside one. Corner radius 6px.

## Check results

Each has a colour, a shape and a word, so it reads in greyscale too.

| Result | Colour | Icon | Border |
|---|---|---|---|
| Pass | green | check in a circle | solid |
| Fail | red | cross in an octagon | solid |
| Cannot check | amber | dashed circle | dashed |

A case status is not a result: it has an icon and a word in neutral colours. Only Waiting for review and Waiting for approval are filled, so that what waits for a person stands out; every other status has the outline. The two that wait are told apart by icon and word.

## Queue screen

`/` is the first page after the login, for every role: one plain table, newest first, with no title block, cards or numbers above it. Its heading is for screen readers.

- Under the status of a case that waits, its reason in words, in secondary text; with more reasons, the first and how many more.
- "—" is what has not been read yet, or a total the type does not have; "Não informado" is what is missing.
- A row opens its document. It has one link, the document's type and number, stretched over the row: the focus outlines the whole row, and it opens in a new tab like any link.
- The page number is in the address, so going back from a document returns to the same page.
- It asks the server again every 5 seconds. A request that fails keeps the rows and says that they may be old.
- A sender has one quiet line above it to send a file: the document type, with no default, and a drop field with a button (stacked on a phone).
- What happens to the file is said under that line, with an icon and words in neutral colours.

## Document screen

`/cases/{id}` shows why one document waits. The title has the document type and number, the supplier, the total and the status.

- Columns: from 1024px, the paper on the left (about 60%, A4, stays in view) and the evidence on the right (at least 400px). Below that, only the evidence shows; the paper opens full screen from a button under the sentence, from an open check or from a field, and closing returns to where it was opened.
- On the paper, the selected values are outlined with some air around them; the viewer keeps only its zoom, in the application's theme and language, and no control floats over the page. A selection with no place on the paper is said in words.
- Order of the evidence: one sentence that says why it waits, with the amount and percent when the check has them, then its rule and policy; the warning about hidden text, in neutral colours; the checks, the ones that did not pass open and the passed ones closed in one line; the fields read, item by item; the history. The decision goes at the end.
- The history is one quiet table, oldest first: what happened, with its reason under it, who and when. On a phone a line is a block. A person's reason is quoted as written, a refusal has its words. A change of status by new check results while a person was deciding is the platform's, and names who was deciding. It is loaded again with the case; while it loads or when it fails, the rest of the page works as before.
- The sentence is the largest text of the column (24px). Everything else stays quiet.
- The stored explanation stands inside the checks, under their title and above the first one, only while the case waits: a line that names who wrote it (code or the model, each with its icon) and says that the check results are what counts, then the text, in Portuguese as the server wrote it. It is a note in neutral colours, not an alert.
- Selection: one check or one field at a time, shown by a bar at its left and a fill, not by colour alone. The screen opens on the first check that did not pass. A selection scrolls into view only after the person makes it.
- A value that was not read well is shown as printed, or as "Não informado", never formatted as a good one.
- Money in a field or a check shows 2 to 6 decimals, as a unit price has. Only an invoice has a total in the title.
- What could not be checked shows "—" as its difference. No code of the server reaches the screen: each has its words.
- The mark on the paper has its own colour for the outline, so it is found on white and on a dark head; only its tint is mixed with the page, and it is light, so that light text on a dark head stays bright.

## Delivery sheet

A sheet is not a PDF, so the lines that were read stand where the paper would, with no viewer and no full screen.

- The block has a heading, the button that downloads the file, the delivery date and the order numbers, then a table: line, item, description, quantity. Each value has its cell under it, in secondary text. Only what the server answers is shown.
- From 1024px it stays in view like the paper, and many lines scroll inside the table. Below that it follows the sentence.
- A selected value or check marks its cells with the same bar and fill. The table scrolls to the first one; below 1024px the page does.
- A value that was not read well is shown as printed, with its state.
- The fields read keep only the header of the sheet.
- Above the lines, "Columns of this sheet" says which letter was taken for code, description and quantity, as a proposal; once confirmed it is one line with no button. No letter can be typed: a sheet with a wrong column is sent back.
- Only a reviewer confirms, once, a waiting sheet with a known supplier and a quantity column. The button is outline, so the decision bar keeps the one filled button.
- What became of the press is said under the button, with an icon, and stays when the button goes.

## Decision

- A bar at the bottom of the evidence column, in view while the column scrolls. What takes the focus or is selected is never left under it.
- It shows only the actions the server allows. With none there is no bar; what has just happened may stay.
- "Reject" and "Send back" are outline, neutral buttons. The one filled button is at the right: "Approve", or "Pass to approver" for a reviewer, when offered. No green or red.
- Beside the buttons: the supplier, and the total (only an invoice has one). On a phone the buttons go under them.
- Every action but "Approve" asks for a reason in a dialog titled with the action and the document. Spaces are no reason. The text is kept until a decision is recorded, also after a refusal or no answer.
- What happened is said in the bar, with an icon, in neutral colours. With no answer from the server it says neither that it failed nor that it worked: the case is loaded again, and only then are the buttons offered; the bar names the status the case has.
- A decision is only about values the person had in front of them: at the press to approve, or when the dialog opened. The second click of a double click sends nothing, and a case that may be decided is not loaded again by coming back to the tab or to the network.
- A case opened again shows the values kept from before, and offers the buttons only when the fresh ones are there.
- When the values on the screen are no longer the ones the person had, however they arrived, the bar says that the data changed, also with no action to offer. Not once the case is decided, nor right after this screen passed it to the approver.
- When the button that was pressed goes, even if it comes back, the focus is on what happened, not on the button. It moves there once for each decision or retry, never again at a later load.

## Words

Portuguese (Brazil) first, English second, the choice remembered. Every text lives in `frontend/src/i18n/locales`: one file per screen and one shared. The lint check fails on a text written in the code or missing in a language.

## What we do not do

- No sidebar, no link to a screen that does not exist.
- No second accent, gradient or decoration.
- No green, red or amber outside check results, not in messages or buttons.
- No meaning carried by colour alone.
- No animation that the person did not cause.
