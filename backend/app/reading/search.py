"""Finds a value in the visible text, as a whole word or number."""

import re
from dataclasses import dataclass
from itertools import pairwise

from app.reading.pdf import Char, Word, normalize, same_line

# A dot, comma, dash or slash holds the parts of one number or code together
_BEFORE = r"(?<![^\W_])(?<![^\W_][.,/-])"
_AFTER = r"(?![^\W_])(?![.,/-][^\W_])"
_DASH = "[-‐‑‒–—−]"  # each of them can be a minus sign
_BREAK = re.compile("[\t\n\f]")  # where a cell of the page ends, see _gap
# An amount may also be negative in brackets that open before it and close in its
# cell, or by a mark of the whole cell: "(-)", or a dash that ends it
_OPENS = re.compile(r"\( ?(?:R\$[ \t]?)?$")
_MARKED = re.compile(rf"\( ?{_DASH} ?\)|{_DASH}$")
_RATE = re.compile(" ?%")  # a number before it is a rate, never an amount
# Where two pieces of the text are one number: a space as the thousands mark, or
# a point or comma that ends a line
_SEAM = re.compile(
    r"(?<![\w.,/])(?<![^\W_]-)(?:"
    r"\d{1,3}( )(?=\d{3}(?!\d))"
    r"|\d{1,3}(?:\.\d{3})*(\.\n)(?=\d{3}(?!\d))"
    r"|(?:\d{1,3}(?:\.\d{3})+|\d+)(,\n)(?=\d)"
    r")"
)


@dataclass(frozen=True)
class Place:
    page: int
    boxes: list[list[float]]  # one per line of the value
    x: float  # left edge of its first letter
    y: float  # baseline of its first line
    size: float
    span: tuple[int, int]  # in the text
    cell: tuple[int, int]  # the span with all that is close before and after it


def _lines(chars: list[Char]) -> list[list[Char]]:
    lines = [[chars[0]]]
    for last, char in pairwise(chars):
        if same_line(last, char):
            lines[-1].append(char)
        else:
            lines.append([char])
    return lines


def _gap(last: Char, char: Char) -> str:
    """What stands between two words of a page: a space when they are close on one
    line, a newline when the second is on a next line, and else a tab."""
    near = char.box[0] - last.box[2] <= last.size  # not far to the right
    if not same_line(last, char):  # a next line is lower, and not far off
        return "\n" if char.y < last.y and near else "\t"
    return " " if near and last.box[0] <= char.box[0] else "\t"


class Text:
    def __init__(self, words: list[Word]) -> None:
        self.words = words
        self.cells: list[list[Word]] = []  # words that stand close on one line
        letters: list[str] = []
        self._chars: list[tuple[int, Char] | None] = []
        last: Word | None = None
        for word in words:
            gap = "\f"  # a value never runs from one page to the next
            if last:
                if word.page == last.page:
                    gap = _gap(last.chars[-1], word.chars[0])
                letters.append(gap)
                self._chars.append(None)
            if gap != " ":
                self.cells.append([])
            self.cells[-1].append(word)
            last = word
            for char in word.chars:
                letters.extend(char.text)
                self._chars.extend([(word.page, char)] * len(char.text))
        self.text = "".join(letters)
        seams = list(_SEAM.finditer(self.text))
        self._cut_end = {seam.start(seam.lastindex or 0) for seam in seams}
        self._cut_start = {seam.end(seam.lastindex or 0) for seam in seams}

    def find(self, value: str | None, *, amount: bool = False) -> list[Place]:
        """Every place of the value, in the order of the file. An `amount`, money
        or a quantity, is left out where the page shows it as a rate or may show it
        as negative."""
        wanted = " ".join(normalize(value or "").split())
        if not wanted:
            return []
        pattern = re.escape(wanted).replace(r"\ ", "[ \t\n]")
        if wanted[-1].isdecimal():
            pattern = f"{pattern}(?!{_DASH})"
        signed = None  # a minus sign makes it another number
        if wanted[0].isdecimal() or wanted.startswith("R$"):
            # A dash beside "R$" is always a sign. With only a space after it, it
            # is one for amounts, but may be a separator before an identifier
            space = " ?" if amount or "," in wanted or wanted.startswith("R$") else ""
            signed = re.compile(
                rf"(?:{_DASH} ?R\$[ \t]?|R\$ ?{_DASH} ?|{_DASH}{space})$"
            )
        places: list[Place] = []
        for match in re.finditer(_BEFORE + pattern + _AFTER, self.text):
            start, end = match.span()
            if start in self._cut_start or end in self._cut_end:
                continue  # only a part of a number
            if signed and signed.search(self.text, max(0, start - 8), start):
                continue
            opens = max(self.text.rfind(gap, 0, start) for gap in "\t\n\f") + 1
            after = _BREAK.search(self.text, end)
            cell = opens, after.start() if after else len(self.text)
            if amount and (
                _RATE.match(self.text, end)
                or _MARKED.search(self.text[slice(*cell)])
                or _OPENS.search(self.text, max(0, start - 6), start)
                and ")" in self.text[end : cell[1]]
            ):
                continue
            found = [item for item in self._chars[start:end] if item]
            page, first = found[0]
            boxes: list[list[float]] = []
            for line in _lines([char for _, char in found]):
                left, bottom, right, top = zip(*(c.box for c in line), strict=True)
                edges = min(left), min(bottom), max(right), max(top)
                boxes.append([round(edge, 2) for edge in edges])
            x, y, size = first.box[0], first.y, first.size
            places.append(Place(page, boxes, x, y, size, (start, end), cell))
        return places

    def written(self, shape: str) -> list[str]:
        """Each whole word or number of the text that the pattern `shape` matches."""
        found = re.finditer(f"{_BEFORE}(?:{shape}){_AFTER}", self.text)
        return list(dict.fromkeys(match[0] for match in found))

    def lowest_baseline(self, place: Place) -> float:
        """That of the lowest line of a place."""
        chars = [item[1] for item in self._chars[slice(*place.span)] if item]
        return min(line[0].y for line in _lines(chars))
