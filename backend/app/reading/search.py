"""Finds a value in the visible text, as a whole word or number."""

import re
import unicodedata
from dataclasses import dataclass
from itertools import pairwise

from app.reading.pdf import Char, Word, same_line

# A dot, comma, dash or slash holds the parts of one number or code together
_BEFORE = r"(?<![^\W_])(?<![^\W_][.,/-])"
_AFTER = r"(?![^\W_])(?![.,/-][^\W_])"


@dataclass(frozen=True)
class Place:
    page: int
    boxes: list[list[float]]  # one per line of the value
    x: float  # left edge of its first letter
    y: float  # baseline of its first line
    size: float


def _lines(chars: list[Char]) -> list[list[Char]]:
    lines = [[chars[0]]]
    for last, char in pairwise(chars):
        if same_line(last, char):
            lines[-1].append(char)
        else:
            lines.append([char])
    return lines


class Text:
    def __init__(self, words: list[Word]) -> None:
        letters: list[str] = []
        self._chars: list[tuple[int, Char] | None] = []
        page = 0
        for word in words:
            if letters:  # a value never runs from one page to the next
                letters.append(" " if word.page == page else "\n")
                self._chars.append(None)
            page = word.page
            for char in word.chars:
                letters.extend(char.text)
                self._chars.extend([(page, char)] * len(char.text))
        self.text = "".join(letters)

    def find(self, value: str | None) -> list[Place]:
        """Every place of the value, in the order of the file."""
        wanted = " ".join(unicodedata.normalize("NFKC", value or "").split())
        if not wanted:
            return []
        pattern = re.escape(wanted)
        if wanted[0].isdigit():
            pattern = f"(?<!-){pattern}"  # a minus sign makes it another number
        if wanted[-1].isdigit():
            pattern = f"{pattern}(?!-)"
        places: list[Place] = []
        for match in re.finditer(_BEFORE + pattern + _AFTER, self.text):
            found = [item for item in self._chars[slice(*match.span())] if item]
            page, first = found[0]
            boxes: list[list[float]] = []
            for line in _lines([char for _, char in found]):
                left, bottom, right, top = zip(*(c.box for c in line), strict=True)
                edges = min(left), min(bottom), max(right), max(top)
                boxes.append([round(edge, 2) for edge in edges])
            places.append(Place(page, boxes, first.box[0], first.y, first.size))
        return places
