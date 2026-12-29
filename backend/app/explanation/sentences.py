"""A text as sentences, each with the words that it quotes."""

import re
import unicodedata
from collections.abc import Iterator
from typing import NamedTuple

from app.explanation.words import normalise

QUOTE_MARKS = '"“”«»„‹›'  # one that is left in a sentence has no pair
_QUOTE = re.compile(
    r'"([^"]*)"|“([^“”]*)”|«([^«»]*)»|„([^„“”]*)[“”]|‹([^‹›]*)›'
    # a single mark between two letters is an apostrophe
    r"|(?<!\w)‘((?:[^‘’]|(?<=\w)’(?=\w))*)’(?!\w)"
    r"|(?<!\w)'((?:[^']|(?<=\w)'(?=\w))*)'(?!\w)"
)
_ITEM = re.compile(r"\s*(?:[-*+•–—]|(?P<numbered>(?:[0-9]{1,2}|[a-z])[.)]))\s+")
# The look behind and the "++" keep a long run of dots from being read again and again
_END = re.compile(r"(?<![.!?…])[.!?…]++[)\]]*+(?=\s|$)")
_ABBREVIATION = re.compile(
    r"(?<!\w)(?:art|n|sr|sra|ltda|cl|p[aá]g|p|inc|se[cç])$", re.IGNORECASE
)
_DOTTED = re.compile(r"[0-9]\.[0-9]+$")
_HERE = "\x00"  # where a quote was


class Sentence(NamedTuple):
    text: str  # normalised, without its quotes
    quotes: list[str]  # normalised, without final punctuation


def sentences(text: str) -> list[Sentence]:
    quotes: list[str] = []

    def take(match: re.Match[str]) -> str:
        inner = match[match.lastindex or 0]
        quotes.append(normalise(inner).rstrip(" .,;:!?"))
        after = match.string[match.end() :].lstrip()
        ends = inner.rstrip().endswith((".", "!", "?", "…"))
        # the sentence ends with its quote only if a capital letter comes next
        return _HERE + "." * (ends and (not after or after[0].isupper()))

    shown = "".join(c for c in text if unicodedata.category(c) != "Cf" and c != _HERE)
    masked = _QUOTE.sub(take, shown)
    in_order = iter(quotes)
    return [
        Sentence(
            normalise(piece.replace(_HERE, " _ ")),
            [next(in_order) for _ in range(piece.count(_HERE))],
        )
        for block in _blocks(masked)
        for piece in _split(block)
        if any(c.isalnum() or c == _HERE for c in piece)
    ]


def _blocks(text: str) -> list[str]:
    """Each paragraph and each list item, with its wrapped lines joined."""
    blocks, in_item = [""], False
    for line in text.splitlines():
        item = _ITEM.match(line)
        if item and item["numbered"] and not in_item:
            # "2." may also be a number that a wrapped line starts with
            before = blocks[-1].rstrip()
            if before and before[-1] not in ".:;!?":
                item = None
        if item:
            blocks.append(line[item.end() :])
            in_item = True
        elif in_item or not line.strip():
            blocks.append(line)
            in_item = False
        else:
            blocks[-1] += f" {line}"
    return blocks


def _split(block: str) -> Iterator[str]:
    start = 0
    for end in _END.finditer(block):
        if end[0] == ".":
            tail = block[max(start, end.start() - 8) : end.start()]
            if _ABBREVIATION.search(tail):
                continue
            if _DOTTED.search(tail) and block[end.end() :].lstrip()[:1].islower():
                continue
        yield block[start : end.end()]
        start = end.end()
    yield block[start:]
