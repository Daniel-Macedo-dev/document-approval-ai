"""Turns the answer of the model into fields, each checked against the page."""

import re
from dataclasses import dataclass
from itertools import combinations, pairwise, product
from math import inf

from app.core.config import settings
from app.reading.answer import InvoiceAnswer
from app.reading.pdf import Word, normalize
from app.reading.search import Place, Text
from app.reading.values import convert
from app.schemas.cases import ReadField
from app.statuses import DocumentType, FieldState
from app.truth import FIELD_NAMES

_COLUMNS = ("quantity", "unit_price", "line_total")  # from left to right
_QUANTITY_HEADS = {"qtd", "qtde", "qde", "quant", "quantidade"}
# With its marks or without them
# Or with a slash and a dash of any kind, spaces or a cut between, or letters
_CNPJ = re.compile(
    r"(?<!\d)\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}(?!\d)"
    r"|(?<!\d)[^\W_]{2}[ .\t\n]{1,3}[^\W_]{3}[ .\t\n]{1,3}[^\W_]{3}[ \t\n]?/[ \t\n]?"
    r"[^\W_]{4}[ \t\n]?[-\u00ad\u2010-\u2015\u2212][ \t\n]?\d{2}(?!\d)"
)
# A label, with the words up to its number
_CNPJ_LABEL = re.compile(r"(?i)c\.?\s?n\.?\s?p\.?\s?j[^\d]{0,40}(?=\d)")
# The label words of each charge in a totals block, the preferred one first
_CHARGES = {
    "freight": ("frete", "fretes"),
    "discount": ("desconto", "descontos"),
    "taxes": ("ipi",),
    "other_charges": ("outras", "seguro"),
}
_LABELS = {label for labels in _CHARGES.values() for label in labels} | {"icms"}
_AMOUNTS = {*_COLUMNS, *_CHARGES, "total"}  # money and quantities
# What names a due date or an order number on a page, with all that may stand
# between it and the value. On a DANFE the number of an instalment names its date
_NAMED_BY = {
    "due_date": r"(?:\bven[cç]\w*|\bvcto\b)\W{0,12}(?:em\b\W{0,3})?|(?:^|,\d\d )00\d ",
    "order_number": (
        r"(?:\bpedidos?\b(?: de compra| do cliente)?|\bordem de compra\b)"
        r"\W{0,12}(?:n[ºo.]*\W{1,3})?"
    ),
}

Line = dict[str, str | None]
# Where a sentence of a contract ends: a point before a new one or a clause number,
# or a form that was taken out
_END = re.compile(r"\0|\.(?=\s*\Z|\s+(?:[A-ZÀ-Þ]|\d+\.\d))")


@dataclass(frozen=True)
class Row:
    """The band of the page that one line of the invoice takes."""

    anchor: Place
    bottom: float

    def holds(self, place: Place, above: float = 0.8) -> bool:
        top = self.anchor.y + above * self.anchor.size
        return place.page == self.anchor.page and self.bottom < place.y <= top


def _clean(printed: str | None) -> str | None:
    return " ".join((printed or "").split()) or None


def _printed(value: str | None) -> str | None:
    """As `_clean`, and None for a JSON null written as text."""
    printed = _clean(value)
    return None if printed and printed.casefold() == "null" else printed


def _no_value(name: str) -> ReadField:
    return ReadField(
        name=name,
        value=None,
        original_text=None,
        state=FieldState.unclear,
        page=None,
        boxes=None,
        cell=None,
    )


def _field(
    name: str, printed: str | None, place: Place | None, doubted: bool = False
) -> ReadField:
    value = None if printed is None else convert(name, printed)
    if value is None:
        place = None
    state = FieldState.found if place else FieldState.unclear
    return ReadField(
        name=name,
        value=printed if value is None else value,
        original_text=printed,
        state=FieldState.missing if printed is None and not doubted else state,
        page=place.page if place else None,
        boxes=place.boxes if place else None,
        cell=None,
    )


def _beside(place: Place, start: Place, text: Text) -> bool:
    """Whether a place is on a baseline of another, or between two of them."""
    low, half = text.lowest_baseline(start), 0.5 * start.size
    return place.page == start.page and low - half <= place.y <= start.y + half


def _rows(text: Text, lines: list[Line]) -> list[Row | None]:
    """A line starts at its item code or at its description."""
    anchors: list[Place | None] = []
    last: Place | None = None
    for line in lines:
        found = {name: text.find(value) for name, value in line.items()}
        starts = [
            p
            for name in ("item", "description")
            for p in found[name]
            # further down the document than the line before
            if last is None
            or (p.page, -p.y)
            > (last.page, 0.5 * last.size - text.lowest_baseline(last))
        ]
        anchor = min(
            starts,
            # the one with most values of the line beside it, then an item code,
            # then from the top
            key=lambda c: (
                -sum(any(_beside(p, c, text) for p in ps) for ps in found.values()),
                c not in found["item"],
                c.page,
                -c.y,
                c.x,
            ),
            default=None,
        )
        if anchor:  # its block reaches down to the last line of its description
            low = text.lowest_baseline(anchor) - 0.5 * anchor.size
            longer = [
                p
                for p in found["description"]
                if _beside(p, anchor, text)
                and text.lowest_baseline(p) < low
                and "\t" not in text.text[slice(*p.span)]
            ]
            anchor = min(longer, key=text.lowest_baseline, default=anchor)
        anchors.append(anchor)
        last = anchor or last
    rows: list[Row | None] = []
    for anchor, following in pairwise([*anchors, None]):
        if anchor is None:
            rows.append(None)
        elif following and following.page == anchor.page:
            rows.append(Row(anchor, following.y + 0.8 * following.size))
        else:
            low = text.lowest_baseline(anchor)
            rows.append(Row(anchor, low - 1.5 * anchor.size))
    return rows


def _in_order(places: dict[str, list[Place]], names: list[str]) -> dict[str, Place]:
    """One place for each name, from left to right at about one height, or nothing."""
    chains = (
        chain
        for chain in product(*(places[name] for name in names))
        if chain
        and all(left.x < right.x for left, right in pairwise(chain))
        and max(p.y for p in chain) - min(p.y for p in chain)
        <= 0.5 * min(p.size for p in chain)
    )
    best = min(chains, key=lambda c: (c[len(c) // 2].x, -c[0].x, c[-1].x), default=())
    return dict(zip(names, best, strict=False))


def _columns(places: dict[str, list[Place]]) -> dict[str, Place]:
    """The places of the three numbers of a row; those in doubt are left out."""
    names = [name for name in _COLUMNS if places[name]]
    if whole := _in_order(places, names):
        return whole
    # Order only: a pair on two heights must not leave the third number trusted
    doubted = {
        name
        for pair in combinations(names, 2)
        if not any(a.x < b.x for a in places[pair[0]] for b in places[pair[1]])
        for name in pair
    } or set(names)
    return _in_order(places, [name for name in names if name not in doubted])


def _key(name: str, value: str) -> str:
    """The same for two ways of writing one value."""
    return re.sub(r"\W", "", convert(name, value) or value).upper().lstrip("0")


def _one_or_two(name: str, printed: list[str]) -> Line:
    """The first value and, when the answer has a different one, the second."""
    values = [value for value in map(_clean, printed) if value]
    found: Line = {name: values[0] if values else None}
    first = _key(name, values[0]) if values else ""
    if other := next((v for v in values if _key(name, v) != first), None):
        found[f"{name}.2"] = other
    return found


def _near(place: Place, words: list[Word]) -> list[Word]:
    """The words of the page that may label a place: a watermark is none."""
    return [
        word
        for word in words
        if word.page == place.page and word.chars[0].size <= 1.5 * place.size
    ]


def _on_line(place: Place, words: list[Word]) -> list[Word]:
    """Those left of a place on its line, from left to right."""
    left = [
        word
        for word in _near(place, words)
        if abs(word.chars[0].y - place.y) <= 0.5 * place.size
        and word.chars[0].box[0] < place.x
    ]
    return sorted(left, key=lambda word: word.chars[0].box[0])


def _above(place: Place, cells: list[list[Word]], height: float) -> list[Word]:
    """The cell that heads the column of a place: of those above it by `height`
    at most, the one furthest right that starts before the place ends."""
    over = [
        cell
        for cell in cells
        if _near(place, cell[:1])
        and 0.5 * place.size < cell[0].chars[0].y - place.y <= height
        and cell[0].chars[0].box[0] < place.boxes[0][2]
    ]
    return max(over, key=lambda cell: cell[0].chars[0].box[0], default=[])


def _shape(name: str, value: str) -> str:
    """A pattern for the values written the way this one is."""
    if name == "due_date":
        return r"\d{2}/\d{2}/\d{4}"
    # With letters in front, a number of any length; alone, one as long as this
    return re.sub(
        r"\d+",
        lambda run: r"\d+" if value[0].isalpha() else rf"\d{{{len(run[0])}}}",
        re.escape(normalize(value)),
    )


def _named(name: str, value: str, text: Text) -> dict[str, tuple[str, Place]]:
    """By key, each value written like this one that the page names as its kind."""
    shape = _shape(name, value)
    # the label, and then nothing but the values listed before
    label = rf"(?:{_NAMED_BY[name]})(?:(?:{shape})(?: e | ?[,/;&+] ?))*$"
    found: dict[str, tuple[str, Place]] = {}
    for written in text.written(shape):
        for place in text.find(written):
            captions = [_on_line(place, text.words)]
            if place.cell[0] == place.span[0]:  # it opens its cell: a label above
                captions.append(_above(place, text.cells, 2 * place.size))
            said = ["".join(f"{w.text} " for w in words) for words in captions]
            # And its cell alone: text of a margin may stand on the same line
            said.append(text.text[place.cell[0] : place.span[0]])
            if any(re.search(label, words, re.IGNORECASE) for words in said):
                found.setdefault(_key(name, written), (written, place))
    return found


def _left_out(name: str, header: Line, text: Text) -> dict[str, Place | None]:
    """When the answer has one value and the page names another: adds the second
    to `header` and gives its place, or, when it is not clear which the values
    are, takes the place of the first away. A due date that the page names and
    the answer leaves out has no place either."""
    value = header[name]
    if value is None:
        return {name: None} if name == "due_date" and _named(name, "", text) else {}
    if f"{name}.2" in header:
        return {}
    others = _named(name, value, text)
    own = others.pop(_key(name, value), None)
    if not others:
        return {}
    if own is None or len(others) > 1:
        return {name: None}
    ((header[f"{name}.2"], place),) = others.values()
    return {f"{name}.2": place}


def _long_number(header: Line, text: Text) -> dict[str, Place | None]:
    """A DANFE writes its number short on the stub and in full in its box: takes
    into `header` a longer writing of the number that stands right after "Nº"."""
    if (printed := header["number"]) is None:
        return {}
    key = _key("number", printed)
    for written in text.written(r"\d+(?:\.\d+)*"):
        if len(written) > len(printed) and _key("number", written) == key:
            for place in text.find(written):
                before = text.text[place.cell[0] : place.span[0]]
                if re.search(r"\bN[º°]\.? ?$", before):
                    header["number"] = written
                    return {"number": place}
    return {}


def _supplier_cnpj(header: Line, text: Text) -> dict[str, Place | None]:
    """When the answer gives no CNPJ for the supplier, or the buyer's: takes the one
    that the block of the issuer prints into `header` and gives its place. Gives no
    place when the owner of another is not shown, or when the answer has the buyer's
    and the page prints no other that is read."""
    buyer, printed = settings.BUYER_CNPJ, header["supplier_cnpj"]
    if printed and convert("supplier_cnpj", printed) != buyer:
        return {}
    others = {re.sub(r"\D", "", found): found for found in _CNPJ.findall(text.text)}
    buyers = text.find(others.pop(buyer, None))
    if not others:  # the buyer's own is never the supplier's
        return {"supplier_cnpj": None} if printed else {}
    # The block of the issuer comes first: only one other CNPJ, with its marks, on
    # page 1, no lower than the buyer's, no other owner up to the supplier's name
    written = next(iter(others.values()))
    places = [place for place in text.find(written) if place.page == 1]
    place = max(places, key=lambda p: p.y, default=None)
    # In its cell, only the label or the name of the supplier may stand before it
    known = {"cnpj", "cpf", "inscrita", "inscrito", "sob"}
    known |= set(re.findall(r"\w+", (header["supplier_name"] or "").lower()))
    before = text.text[place.cell[0] : place.span[0]].lower() if place else ""
    tops = [p.y for p in text.find(header["supplier_name"]) if p.page == 1]
    top = min((y for y in tops if place and y > place.y + place.size / 2), default=inf)
    # Whole cells, with the line of the name but not the name itself
    block = " ".join(
        word.text
        for cell in text.cells
        for word in cell
        if place
        and word.page == 1
        and cell[0].chars[0].box[0] < place.boxes[0][2]
        and -0.5 * place.size
        <= word.chars[0].y - place.y
        <= max(top - place.y, 1.5 * place.size) + 0.5 * place.size
    ).replace(header["supplier_name"] or " ", " ")
    if (
        len(others) == 1
        and place
        and {".", "/", "-"} <= set(written)
        # A label with a number that is not read as a CNPJ may be the supplier's own
        and all(
            _CNPJ.match(text.text, m.end()) for m in _CNPJ_LABEL.finditer(text.text)
        )
        and not re.search(r"[\t\n]", written)
        and any(b.page == 1 and b.y <= place.y + 0.5 * place.size for b in buyers)
        and set(re.findall(r"[^\W\d]{3,}", before)) <= known
        and not re.search(
            "transport|destinat|cliente|comprador|cobra|cedente|benefici|entrega|banco",
            block,
            re.IGNORECASE,
        )
    ):
        header["supplier_cnpj"] = written
        return {"supplier_cnpj": place}
    return {"supplier_cnpj": None}


def _charge_names(place: Place, text: Text) -> set[str]:
    """The words that name the amount at a place: the last charge label left of it
    with no number and no other cell of words between, or else the words that head
    its column."""

    def bare(word: str) -> str:
        return re.sub(r"[^a-z]", "", word.lower())

    left = _on_line(place, text.words)
    line = " ".join(word.text for word in left)
    since = re.split(r"\d", re.sub(r"[\d.,]+ ?%", "", line))[-1]  # a rate is kept
    if beside := [name for name in map(bare, since.split()) if name in _LABELS]:
        name = beside[-1]
        at = max((i for i, w in enumerate(left) if bare(w.text) == name), default=0)
        own = next(cell for cell in text.cells if left[at] in cell)
        after = [word.text for word in left[at:] if word not in own]
        # A label with a word for its value after the colon names nothing beyond
        said = " ".join(word.text for word in own[own.index(left[at]) :])
        answered = re.search(r":\s*(?!R\$)[^\W\d_]", said)
        closed = answered and not any(_covers(place, word) for word in own)
        if not closed and not re.search(r"[^\W\d_]{3}", " ".join(after)):
            return {name}
    return {bare(word.text) for word in _above(place, text.cells, 2 * place.size)}


def _charge_place(
    name: str, places: list[Place], text: Text, total: Place | None
) -> Place | None:
    """Which of the places outside the product lines is that of a charge: only one
    that its own label names."""
    named = [(place, _charge_names(place, text)) for place in places]
    kept: list[Place] = []
    for wanted in _CHARGES[name]:
        if kept := [place for place, names in named if wanted in names]:
            break
    if len(kept) == 1:
        return kept[0]
    if total is None:
        return None
    level = total.y

    def height(place: Place) -> float:
        return abs(place.y - level)

    # the nearest in height to the total, when one is clearly nearer
    near = sorted((p for p in kept if p.page == total.page), key=height)
    if len(near) > 1 and height(near[1]) - height(near[0]) <= 0.5 * total.size:
        return None
    return next(iter(near), None)


def _header_place(
    name: str,
    printed: str | None,
    text: Text,
    rows: list[Row | None],
    total: Place | None = None,
) -> Place | None:
    places = text.find(printed, amount=name in _AMOUNTS)
    outside = [p for p in places if not any(row and row.holds(p) for row in rows)]
    if name == "total":  # the last one outside the lines, never that of a line
        return max(outside, key=lambda p: (p.page, -p.y), default=None)
    if name in _CHARGES:  # never a place inside a line
        return _charge_place(name, outside, text, total)
    return next(iter(outside or places), None)


def _start_numbers(row: Row, text: Text) -> list[Word]:
    """The numbers of the page at any height of the start of a row."""
    half = 0.5 * row.anchor.size
    low = text.lowest_baseline(row.anchor) - half
    return [
        word
        for word in text.words
        if word.page == row.anchor.page
        and low <= word.chars[0].y <= row.anchor.y + half
        and convert("unit_price", word.text) is not None
    ]


def _stacked(place: Place, numbers: list[Word]) -> bool:
    """Whether a second number stands above or under a place, in its column."""
    left, _, right, _ = place.boxes[0]
    return any(
        abs(word.chars[0].y - place.y) > 0.5 * place.size
        and word.chars[0].box[0] < right
        and word.chars[-1].box[2] > left
        for word in numbers
    )


def _heads_quantity(word: Word) -> bool:
    return re.sub(r"[^a-z]", "", word.text.lower()) in _QUANTITY_HEADS


def _parts(word: Word) -> list[Word]:
    """Two column names printed as one word, "CFOPQtde", as two words."""
    if not _heads_quantity(word):
        for at in range(len(word.chars) - 3, 2, -1):
            parts = [Word(word.page, word.chars[:at]), Word(word.page, word.chars[at:])]
            if word.chars[at].text[0].isupper() and any(map(_heads_quantity, parts)):
                return parts
    return [word]


def _quantity_headers(row: Row, titles: list[Word]) -> list[float]:
    """The baselines of the headers of a quantity column over a line."""
    return [
        word.chars[0].y
        for word in _near(row.anchor, titles)
        if _heads_quantity(word)
        and word.chars[0].y > row.anchor.y + 0.5 * row.anchor.size
    ]


def _under_quantity(place: Place, row: Row, text: Text, titles: list[Word]) -> bool:
    """Whether the column header over a place is that of the quantity. Also true
    on a page that shows no such header over the line."""
    if not (over := _quantity_headers(row, titles)):
        return True
    level = min(over)  # the header line, each of its words a column of its own
    line = [
        [word]
        for word in titles
        if abs(word.chars[0].y - level) <= 0.5 * place.size
        and not word.text.startswith("(")
    ]
    # one word, in a header of one word or more
    if not (head := _above(place, line, inf)):
        return False
    cells = ([part for word in cell for part in _parts(word)] for cell in text.cells)
    cell = next((cell for cell in cells if head[0] in cell), [])
    if not (named := [word for word in cell if _heads_quantity(word)]):
        return False
    if head[0] in named:
        return True
    # A word left of that of the quantity names another column
    if head[0].chars[0].box[0] < named[0].chars[0].box[0]:
        return False
    # One to its right may go on with it, but not over two numbers of the row
    left, right = cell[0].chars[0].box[0], cell[-1].chars[-1].box[2]
    under = [
        word
        for word in _start_numbers(row, text)
        if word.chars[0].box[0] < right and word.chars[-1].box[2] > left
    ]
    return len(under) < 2


def _line_places(
    line: Line, row: Row | None, text: Text, titles: list[Word]
) -> dict[str, Place]:
    """The place of each value of a line in its row, without those in doubt."""
    places = {
        name: [
            p
            for p in text.find(value, amount=name in _AMOUNTS)
            # a wrapped description, centred on its row, starts higher
            if row and row.holds(p, 1.5 if name == "description" else 0.8)
        ]
        for name, value in line.items()
    }
    descriptions, quantities = places["description"], places["quantity"]
    # A part of a cell is not the description, and what stands inside that cell
    # is not the number of a column
    places["description"] = [p for p in descriptions if p.cell == p.span]
    for n in _COLUMNS:
        places[n] = [
            p
            for p in places[n]
            if not any(d.cell[0] < p.span[0] < d.cell[1] for d in descriptions)
        ]
    # The numbers of a line are beside its start: one below belongs to the next
    # row, also when the answer gives no number of this one
    if row:
        for n in _COLUMNS:
            places[n] = [p for p in places[n] if _beside(p, row.anchor, text)]
    # A row number, a tax code or a size stands under another header: when some
    # places of the quantity are under its own, only those count
    under = [
        p for p in places["quantity"] if row and _under_quantity(p, row, text, titles)
    ]
    places["quantity"] = under or places["quantity"]
    chosen = _columns(places)
    # With none under it, looked at after the order of the columns, which every
    # place of the quantity tells on
    if not under and chosen.pop("quantity", None) is not None:
        places["quantity"] = []
    chosen |= {n: places[n][0] for n in ("item", "description") if places[n]}
    numbers = _start_numbers(row, text) if row else []
    # With no quantity in its place, taken from the description or unknown on an
    # item of more lines, the model may be one column off: then a number is left
    # over between its unit price and its line total
    deep = row and text.lowest_baseline(row.anchor) < row.anchor.y - row.anchor.size / 2
    if not places["quantity"] and (price := chosen.get("unit_price")):
        total = chosen.get("line_total")
        end = total.x if total else inf
        spare = any(price.boxes[0][2] < word.chars[0].box[0] < end for word in numbers)
        if (spare and (quantities or deep)) or (quantities and not total):
            del chosen["unit_price"]
    # A description that runs over a wide gap took the next cell with it, and
    # then quantity and unit price may be read one column off
    if any("\t" in text.text[slice(*d.span)] for d in descriptions):
        for n in ("description", "quantity", "unit_price"):
            chosen.pop(n, None)
    # A second value in a cell, also when the lines of the start stand so close
    # that both are at the height of the row
    for n in _COLUMNS:
        if n in chosen and _stacked(chosen[n], numbers):
            del chosen[n]
    # Two of the three numbers of a line in doubt leave the third unproven
    doubted = [
        n
        for n in _COLUMNS
        if (given := line[n]) is not None
        and (n not in chosen or convert(n, given) is None)
    ]
    if len(doubted) > 1:
        for n in _COLUMNS:
            chosen.pop(n, None)
    return chosen


def _covers(place: Place, word: Word) -> bool:
    left, bottom, right, top = word.chars[0].box
    x, y = (left + right) / 2, (bottom + top) / 2
    return place.page == word.page and any(
        x0 <= x <= x1 and y0 <= y <= y1 for x0, y0, x1, y1 in place.boxes
    )


def _left_over(
    line: Line,
    row: Row | None,
    chosen: dict[str, Place],
    text: Text,
    titles: list[Word],
) -> bool:
    """Whether the row of a table prints a number that no value of its line took,
    which may be one that the answer leaves out. Not so when a number that the
    answer does give is not printed there."""
    if not row or not _quantity_headers(row, titles):
        return False
    if not all(
        any(_beside(p, row.anchor, text) for p in text.find(line[n], amount=True))
        for n in _COLUMNS
        if line[n] is not None
    ):
        return False
    # The numbers inside a description are of no column
    taken = [*chosen.values(), *text.find(line["description"])]
    return any(
        not any(_covers(place, word) for place in taken)
        for word in _start_numbers(row, text)
    )


def locate(answer: InvoiceAnswer, text: Text) -> list[ReadField]:
    names = FIELD_NAMES[DocumentType.invoice]
    lines: list[Line] = [
        {name: _clean(value) for name, value in line.model_dump().items()}
        for line in answer.lines
    ]
    rows = _rows(text, lines)
    described = [
        place
        for line, row in zip(lines, rows, strict=True)
        for place in text.find(line["description"])
        if row and row.holds(place, 1.5)
    ]
    titles = [  # the words that may name a column: none of a description
        part
        for word in text.words
        if not any(_covers(place, word) for place in described)
        for part in _parts(word)
    ]
    lists = {"due_date": answer.due_dates, "order_number": answer.order_numbers}
    header: Line = {}
    settled: dict[str, Place | None] = {}  # places the answer alone does not give
    for name in names.header:
        if name in lists:
            header |= _one_or_two(name, lists[name])
            settled |= _left_out(name, header, text)
        else:
            header[name] = _clean(getattr(answer, name))
    settled |= _long_number(header, text)
    settled |= _supplier_cnpj(header, text)
    total = _header_place("total", header["total"], text, rows)
    fields = [
        _field(
            name,
            printed,
            settled[name]
            if name in settled
            else _header_place(name, printed, text, rows, total),
            name in settled,
        )
        for name, printed in header.items()
    ]
    for number, (line, row) in enumerate(zip(lines, rows, strict=True), start=1):
        chosen = _line_places(line, row, text, titles)
        more = _left_over(line, row, chosen, text, titles)
        fields += [
            _field(
                f"lines.{number}.{n}", line[n], chosen.get(n), more and n in _COLUMNS
            )
            for n in names.lines
        ]
    return fields
