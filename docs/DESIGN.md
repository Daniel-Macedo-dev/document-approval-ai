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

A case status is not a result: it has an icon and a word in neutral colours. Only Rejected and Sent back are filled, so that they stand out.

## Words

Portuguese (Brazil) first, English second, the choice remembered. Every text lives in `frontend/src/i18n/locales`: one file per screen and one shared. The lint check fails on a text written in the code or missing in a language.

## What we do not do

- No sidebar, no link to a screen that does not exist.
- No second accent, gradient or decoration.
- No green, red or amber outside check results, not in messages or buttons.
- No meaning carried by colour alone.
- No animation that the person did not cause.
