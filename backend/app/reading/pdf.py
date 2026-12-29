"""The words of a PDF with their places, without what a person cannot see."""

import ctypes
import importlib
import math
import re
import threading
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import groupby, pairwise
from typing import Any

from app.schemas.cases import HiddenText

# pypdfium2 carries no types, so it is loaded in a way the type checkers accept
pypdfium2 = importlib.import_module("pypdfium2")
pdfium = importlib.import_module("pypdfium2.raw")

# 0.95 and 0.8 of docs/RULES.md "Hidden text", on a scale of 0 to 255
NEAR_WHITE = 242
LIGHT = 204
SMALLEST_SIZE = 2.0  # points
_LOCK = threading.Lock()  # PDFium must not be used by two threads at once
# NFKC would turn mm² into mm2 and Nº into No
_AS_PRINTED = re.compile("([²³¹ºª])")


def normalize(text: str) -> str:
    """NFKC, except for superscripts and ordinal marks."""
    parts = _AS_PRINTED.split(text)  # those are the odd parts
    return "".join(
        part if index % 2 else unicodedata.normalize("NFKC", part)
        for index, part in enumerate(parts)
    )


@dataclass(frozen=True)
class Char:
    text: str
    box: tuple[float, float, float, float]  # left, bottom, right, top
    y: float  # of the baseline
    size: float  # as drawn, in points


@dataclass(frozen=True)
class Word:
    page: int
    chars: list[Char]

    @property
    def text(self) -> str:
        return "".join(char.text for char in self.chars)


@dataclass(frozen=True)
class Document:
    pages_received: int
    words: list[Word]  # the visible ones, in the order of the file
    hidden: list[HiddenText]

    @property
    def pages_read(self) -> int:
        return len({word.page for word in self.words})


@dataclass(frozen=True)
class _Fill:
    """The inside of a filled path."""

    outlines: list[list[Any]]
    even_odd: bool
    colour: tuple[int, ...]  # red, green, blue and alpha

    def covers(self, x: float, y: float) -> bool:
        crossings = winding = 0
        for outline in self.outlines:
            for (x1, y1), (x2, y2) in pairwise([*outline, outline[0]]):
                if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
                    crossings += 1
                    winding += 1 if y2 > y1 else -1
        return crossings % 2 == 1 if self.even_odd else winding != 0


def _colour(get: Any, *target: Any) -> tuple[int, ...]:
    """Red, green, blue and alpha, from 0 to 255."""
    parts = [ctypes.c_uint() for _ in range(4)]
    get(*target, *parts)
    return tuple(part.value for part in parts)


def _matrix(obj: Any) -> Any:
    raw = pdfium.FS_MATRIX()
    pdfium.FPDFPageObj_GetMatrix(obj, raw)
    return pypdfium2.PdfMatrix.from_raw(raw)


def _objects(
    parent: Any, count: Any, get: Any, outer: Any
) -> Iterator[tuple[Any, int, Any]]:
    """The page objects in drawing order, also those inside forms."""
    for index in range(count(parent)):
        obj = get(parent, index)
        kind = pdfium.FPDFPageObj_GetType(obj)
        if kind == pdfium.FPDF_PAGEOBJ_FORM:
            yield from _objects(
                obj,
                pdfium.FPDFFormObj_CountObjects,
                pdfium.FPDFFormObj_GetObject,
                _matrix(obj).multiply(outer),
            )
        else:
            yield obj, kind, outer


def _fill(obj: Any, outer: Any) -> _Fill | None:
    mode, stroke = ctypes.c_int(), ctypes.c_int()
    pdfium.FPDFPath_GetDrawMode(obj, mode, stroke)
    colour = _colour(pdfium.FPDFPageObj_GetFillColor, obj)
    if mode.value == pdfium.FPDF_FILLMODE_NONE or colour[3] == 0:
        return None
    matrix = _matrix(obj).multiply(outer)
    outlines: list[list[Any]] = []
    for index in range(pdfium.FPDFPath_CountSegments(obj)):
        segment = pdfium.FPDFPath_GetPathSegment(obj, index)
        x, y = ctypes.c_float(), ctypes.c_float()
        pdfium.FPDFPathSegment_GetPoint(segment, x, y)
        kind = pdfium.FPDFPathSegment_GetType(segment)
        if kind == pdfium.FPDF_SEGMENT_MOVETO or not outlines:
            outlines.append([])
        outlines[-1].append(matrix.on_point(x.value, y.value))
    even_odd = mode.value == pdfium.FPDF_FILLMODE_ALTERNATE
    return _Fill(outlines, even_odd, colour)


def _is_white(textpage: Any, index: int, obj: Any) -> bool:
    """Whether everything that paints the letter, fill or outline, is near white."""
    mode = pdfium.FPDFTextObj_GetTextRenderMode(obj) if obj else None
    outline_only = mode in (
        pdfium.FPDF_TEXTRENDERMODE_STROKE,
        pdfium.FPDF_TEXTRENDERMODE_STROKE_CLIP,
    )
    outlined = outline_only or mode in (
        pdfium.FPDF_TEXTRENDERMODE_FILL_STROKE,
        pdfium.FPDF_TEXTRENDERMODE_FILL_STROKE_CLIP,
    )
    paints = [] if outline_only else [pdfium.FPDFText_GetFillColor]
    if outlined:
        paints.append(pdfium.FPDFText_GetStrokeColor)
    return all(min(_colour(get, textpage, index)[:3]) >= NEAR_WHITE for get in paints)


def _is_light(x: float, y: float, fills: list[_Fill]) -> bool:
    """Whether a person sees a light background at the point."""
    seen = [255.0, 255.0, 255.0]  # the paper
    for fill in fills:
        if fill.covers(x, y):
            *rgb, alpha = fill.colour
            seen = [
                old + (new - old) * alpha / 255
                for old, new in zip(seen, rgb, strict=True)
            ]
    return min(seen) >= LIGHT


def same_line(last: Char, char: Char) -> bool:
    return abs(char.y - last.y) <= 0.5 * last.size


def _apart(last: Char, char: Char) -> bool:
    """Whether two letters with no space between them are still two words."""
    return (
        not same_line(last, char)
        or char.box[0] - last.box[2] > 0.6 * last.size
        or char.box[0] < last.box[0] - last.size
    )


def _words(page: Any, number: int) -> list[tuple[bool, Word]]:
    """Each word of the page, with whether it is hidden."""
    fills: list[_Fill] = []
    before: dict[int, int] = {}  # text object: how many fills were drawn before it
    count, get = pdfium.FPDFPage_CountObjects, pdfium.FPDFPage_GetObject
    for obj, kind, outer in _objects(page.raw, count, get, pypdfium2.PdfMatrix()):
        if kind == pdfium.FPDF_PAGEOBJ_TEXT:
            before[ctypes.addressof(obj.contents)] = len(fills)
        elif kind == pdfium.FPDF_PAGEOBJ_PATH and (fill := _fill(obj, outer)):
            fills.append(fill)

    textpage = page.get_textpage()
    words: list[tuple[bool, Word]] = []
    spaced = True
    for index in range(textpage.count_chars()):
        code = pdfium.FPDFText_GetUnicode(textpage, index)
        # PDFium gives a hyphen that ends a line a code of its own
        if pdfium.FPDFText_IsHyphen(textpage, index) == 1:
            code = ord("-")
        if 0xD800 <= code <= 0xDFFF:  # half a character cannot be stored
            code = 0
        text = "".join(normalize(chr(code)).split())
        if not code or not text:
            spaced = True
            continue
        x, y = ctypes.c_double(), ctypes.c_double()
        pdfium.FPDFText_GetCharOrigin(textpage, index, x, y)
        matrix = pdfium.FS_MATRIX()
        pdfium.FPDFText_GetMatrix(textpage, index, matrix)
        size = pdfium.FPDFText_GetFontSize(textpage, index)
        size *= math.hypot(matrix.c, matrix.d)  # with the object's transform
        char = Char(text, textpage.get_charbox(index), y.value, size)
        obj = pdfium.FPDFText_GetTextObject(textpage, index)
        drawn = before.get(ctypes.addressof(obj.contents), 0) if obj else 0
        left, bottom, right, top = char.box
        x0, y0, x1, y1 = page.get_bbox()
        # Too small, wholly outside the page, or white on a light background
        hidden = (
            size < SMALLEST_SIZE
            or not (left < x1 and right > x0 and bottom < y1 and top > y0)
            or (
                _is_white(textpage, index, obj)
                and _is_light((left + right) / 2, (bottom + top) / 2, fills[:drawn])
            )
        )
        if spaced or words[-1][0] != hidden or _apart(words[-1][1].chars[-1], char):
            words.append((hidden, Word(number, [char])))
        else:
            words[-1][1].chars.append(char)
        spaced = False
    return words


def extract(content: bytes) -> Document:
    """Raises when PDFium cannot read the file."""
    with _LOCK:
        pdf = pypdfium2.PdfDocument(content)
        try:
            pages = len(pdf)
            words = [word for i in range(pages) for word in _words(pdf[i], i + 1)]
        finally:
            pdf.close()
    visible = [word for hidden, word in words if not hidden]
    hidden_text = [
        HiddenText(page=page, words=" ".join(word.text for _, word in run))
        for (hidden, page), run in groupby(words, key=lambda w: (w[0], w[1].page))
        if hidden
    ]
    return Document(pages, visible, hidden_text)
