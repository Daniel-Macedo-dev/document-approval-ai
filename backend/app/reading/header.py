"""The header of a delivery sheet, found by code from its column titles.

The columns are a proposal that a person confirms. In doubt, a column stays empty.
"""

import functools
import hashlib
import importlib
import json
import re
import unicodedata
from collections.abc import Iterable, Mapping
from typing import Any, NamedTuple

from rapidfuzz import fuzz

from app.reading.values import convert
from app.truth import SheetColumns

# openpyxl carries no types, so it is loaded in a way the type checkers accept
get_column_letter = importlib.import_module("openpyxl.utils").get_column_letter
At = tuple[int, int]  # row and column, from 1


class Cell(NamedTuple):
    text: str
    value: Any  # None if not to be trusted: no saved result, an error or a boolean
    unsaved: bool = False  # a formula with no saved result


# The words of column titles
_CODE = set("codigo cod referencia ref sku".split())
_DESC = set(
    "descricao desc especificacao discriminacao material materiais produto produtos "
    "mercadoria".split()
)
_QUANTITY = set(
    "qtd qtde qtdade qte qt quant quantidade quantidades vol volume volumes".split()
)
_DELIVERED = set(
    "entr entregue entregues recebido recebida recebidos recebidas conferido "
    "conferida conferidos conferidas atendido atendida".split()
)
_ORDERED = set(  # ordered, invoiced or missing: never the delivered quantity
    "ped pedido pedidos pedida pedidas oc po ordem compra comprada solicitado "
    "solicitada solic faturado faturada fat faturamento nota nf nfe fiscal prevista "
    "previsto pendente saldo devolvido devolvida recusado recusada".split()
)
_MONEY = set("peso valor preco vlr unitario kg".split())  # money or weight
_OTHER = _MONEY | set(  # numbers under these are no count of pieces
    "data hora lote ncm cfop validade obs observacao observacoes medida "
    "comprimento largura altura linha seq".split()
)
_SKIPPED = set("do da de o a no n nr num numero".split())
_FILLER = _SKIPPED | set(
    "item itens resumida resumido un und unid cx pc pcs kg".split()
)
_WORDS = _CODE | _DESC | _QUANTITY | _DELIVERED | _ORDERED | _FILLER
_VOCABULARY = sorted(_WORDS)

# A column with one of these titles that holds order numbers is no ordered quantity
ORDER_KEYS = {"oc", "po", "pedido", "ped compra", "pedido compra", "ordem compra"}
_ORDER = re.compile(r"[A-Za-z]+[-/.]?\d+")
_PLAIN = re.compile(r"\s*-?\d[\d.,]*\s*")  # a number with no word
_NAMES = {"item", "description", "plain_item"}
# The words that a second title may add to a quantity without changing what it counts
_DELIVERING = _QUANTITY | _DELIVERED | _FILLER | {"entrega"}
_SENT = set(
    "enviado enviada enviados enviadas expedido expedida expedidos expedidas".split()
)
_COUNTING = _DELIVERED | _ORDERED | _SENT | {"total", "totais"}  # a second count


class Layout(NamedTuple):
    header_rows: list[int]
    columns: SheetColumns | None
    fingerprint: str  # of the column titles only; empty with no header to reuse


def _words(text: str) -> list[str]:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    return re.findall(r"[a-z0-9]+", plain)


def label_key(text: str) -> str:
    return " ".join(word for word in _words(text) if word not in _SKIPPED)


@functools.lru_cache(maxsize=65536)  # bounded: the words come from an uploaded file
def _known(word: str) -> str:
    """The word of the vocabulary, also for a small typing error in a long one."""
    if word in _WORDS or len(word) < 6:
        return word
    close = (known for known in _VOCABULARY if fuzz.ratio(word, known) >= 90)
    return next(close, word)


def role(title: str) -> str | None:
    """What a column title names. None: not a title, or one with an unknown word."""
    found = {_known(word) for word in _words(title)}
    if title.rstrip().endswith(":") or not found or not found <= _WORDS:
        return None
    for name, words in (
        ("ordered", _ORDERED),
        ("delivered", _DELIVERED),
        ("quantity", _QUANTITY),
        ("item", _CODE),
        ("description", _DESC),
        ("plain_item", {"item"}),  # a code, or only the number of the line
    ):
        if found & words:
            return name
    return None


def counts(title: str) -> bool:
    """Whether a title reads as a quantity, also with an unknown word."""
    words = {_known(word) for word in _words(title)}
    return bool(words & (_QUANTITY | _DELIVERED | _ORDERED))


def _names(title: str) -> bool:
    """Whether a cell under a merged title names a column."""
    words = {_known(word) for word in _words(title)}
    return role(title) is not None or bool(words & (_QUANTITY | _DELIVERED | _ORDERED))


def area(merged: Any, row: int, column: int) -> Any:
    """The merged range that covers the cell, or None."""
    for found in merged:
        if found.min_row <= row <= found.max_row:
            if found.min_col <= column <= found.max_col:
                return found
    return None


def _column_role(titles: list[str]) -> str | None:
    """Of one column; `titles` has the title of the group first, if there is one."""
    lower = role(titles[-1])
    if len(titles) == 1:
        return lower
    return role(" ".join(titles)) if lower in ("quantity", "delivered") else lower


def _counts_lines(values: list[Any]) -> bool:
    numbers = [value for value in values if isinstance(value, int | float)]
    return bool(numbers) and numbers == list(range(1, len(numbers) + 1))


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) or (
        isinstance(value, str) and convert("quantity", value) is not None
    )


def _is_plain(value: Any) -> bool:
    if isinstance(value, str):
        return _PLAIN.fullmatch(value) is not None
    return isinstance(value, int | float)


def _may_count(titles: list[str], values: list[Any]) -> bool:
    """Whether a column with a title not understood may hold a quantity."""
    words = {_known(word) for title in titles for word in _words(title)}
    if words & _QUANTITY:
        return True
    if words <= _SKIPPED and _counts_lines(values):
        return False
    other = bool(values) and all(
        value is not None
        and not isinstance(value, int | float)
        and (not isinstance(value, str) or convert("quantity", value) is None)
        for value in values
    )
    if words & (_DELIVERED | _ORDERED):
        return not other
    return not words & _OTHER and any(map(_is_number, values))


def _digits(texts: Iterable[str]) -> bool:
    return any(c.isdigit() for text in texts for c in text)


def _adds(title: str) -> bool:
    """Whether a title says something else than that a quantity was delivered."""
    return bool({_known(word) for word in _words(title)} - _DELIVERING)


def _signature(texts: dict[int, str]) -> tuple[tuple[int, str], ...]:
    return tuple(sorted((c, " ".join(_words(text))) for c, text in texts.items()))


def _header_row(
    rows: dict[int, dict[int, str]], cells: Mapping[At, Cell], merged: Any
) -> tuple[int | None, bool]:
    """The first row of the header, and whether code can tell which row it is.

    A header titles two columns, one of them a name. With several such rows, as
    after a block of titles, only the lowest can be it, and only as the one row
    with a delivered or a bare quantity.
    """
    found: list[tuple[int, bool]] = []  # the row, and whether it counts pieces
    seen: set[tuple[tuple[int, str], ...]] = set()
    end = width = 0  # the last row of the last header, the cells of the first one
    for row, texts in sorted(rows.items()):
        roles = [named for text in texts.values() if (named := role(text))]
        if row <= end or len(roles) < 2 or not _NAMES & set(roles):
            continue
        if found and not (
            row - 1 not in rows
            or any(map(counts, texts.values()))
            or (len(texts) >= width and not _digits(texts.values()))
        ):
            continue  # a line of the table
        spans = [wide for column in texts if (wide := area(merged, row, column))]
        end = max(
            [row]
            + [wide.max_row for wide in spans]
            + [row + 1 for wide in spans if wide.max_col > wide.min_col]
        )
        if _signature(texts) in seen:
            continue  # the header, printed again
        lines = [rows.get(number, {}) for number in range(row, end + 1)]
        seen.update(map(_signature, lines))
        counted = any(
            role(text) in ("delivered", "quantity")
            or _QUANTITY.intersection(map(_known, _words(text)))
            for line in lines
            for text in line.values()
        )
        found.append((row, counted))
        width = width or len(texts)
    if not found:
        return None, False
    top = found[-1][0]
    # A block of titles has one row of values; more rows are the lines of a table,
    # which would be lost with no sign
    for row, _ in found[:-1]:
        after = next(r for r, _ in found if r > row)
        titled = {column: role(text) for column, text in rows[row].items()}
        coded = "item" in titled.values()
        for column in (c for c, name in titled.items() if name == "plain_item"):
            span = range(row + 1, after)
            values = [cells[n, column].value for n in span if (n, column) in cells]
            coded = coded or (bool(values) and not _counts_lines(values))
        both = coded and "description" in titled.values()
        if both or sum(len(rows.get(n, {})) > 1 for n in range(row + 1, after)) > 1:
            return top, False
    return top, len(found) == 1 or [row for row, counted in found if counted] == [top]


def search(cells: Mapping[At, Cell], merged: Any) -> Layout:
    """The header and the columns it proposes. With no sure header, no column.

    A second row belongs to it only under titles merged across columns, so the
    first line of the table cannot move it.
    """
    rows: dict[int, dict[int, str]] = {}
    for (row, column), cell in cells.items():
        rows.setdefault(row, {})[column] = cell.text
    top, sure = _header_row(rows, cells, merged)
    if top is None:
        return Layout([], None, "")
    if not sure:  # still a header: a tab with no quantity does not stand in for it
        return Layout([top], None, "")
    texts = rows[top]
    groups = {
        column: range(wide.min_col, wide.max_col + 1)
        for column in texts
        if (wide := area(merged, top, column)) and wide.max_col > wide.min_col
    }
    below = rows.get(top + 1, {})
    grouped = {number for group in groups.values() for number in group}
    two = sum(_names(below.get(number, "")) for number in grouped) >= 2 and not any(
        c.isdigit() for text in below.values() for c in text
    )
    titles: dict[int, list[str]] = {}
    for column, text in texts.items():
        for number in groups.get(column, [column]) if two else [column]:
            titles[number] = [text]
    if two:
        for column, text in below.items():
            titles.setdefault(column, []).append(text)
    header_rows = [top, top + 1] if two else [top]
    under: dict[int, list[Any]] = {}
    for (row, column), cell in cells.items():
        if row > header_rows[-1]:
            under.setdefault(column, []).append(cell.value)
    orders = [
        column
        for column, lines in titles.items()
        if label_key(lines[-1]) in ORDER_KEYS
        and any(_ORDER.fullmatch(str(value)) for value in under.get(column, []))
    ]
    # merged titles with no title below: rivals, but their columns are never proposed
    alone = {c for c, group in groups.items() if two and not below.keys() & set(group)}
    # merged titles over what may be a second row of titles, which is not read
    plain = any(_is_plain(cells[top + 1, column].value) for column in below)
    unread = {
        column
        for column, group in groups.items()
        if not (two or plain)
        and below.keys() & set(group if counts(texts[column]) else group[1:])
    }
    # with no second row, a code right under a merged title is not its description
    coded = {
        column
        for column in groups
        if not (two or _digits(below.values()))
        and _CODE.intersection(_words(below.get(column, "")))
    }
    roles_of = {
        column: _column_role(lines)
        for column, lines in titles.items()
        if not two or column in below or column not in grouped or column in alone
    }

    def of(wanted: str) -> list[int]:
        return [column for column, found in roles_of.items() if found == wanted]

    def values_of(column: int) -> list[Any]:
        """Under a merged title judged as one, the values of all its columns."""
        whole = column in alone or not two
        over = groups.get(column, [column]) if whole else [column]
        return [value for number in over for value in under.get(number, [])]

    ordered = [column for column in of("ordered") if column not in orders]
    codes = of("item") or [
        c
        for c in of("plain_item")
        # under a merged title, the column to propose may alone number the lines
        if not (_counts_lines(values_of(c)) or _counts_lines(under.get(c, [])))
    ]
    # under a merged title that has second titles, but none for this column
    blank = [
        column
        for anchor, group in groups.items()
        if two and anchor not in alone
        for column in group
        if column not in below
    ]
    unnamed = [column for column, found in roles_of.items() if found is None] + blank
    unsure = any(_may_count(titles[c], values_of(c)) for c in unnamed)
    # a second delivered quantity, under a title with an unknown word
    again = any(
        (words := {_known(w) for t in titles[column] for w in _words(t)}) & _DELIVERED
        and (words & _QUANTITY or any(map(_is_number, values_of(column))))
        for column in unnamed
    )
    delivered = of("delivered")
    # beside an ordered or unsure column, a bare "quantity" may be either one
    counted = delivered or ([] if ordered or unsure else of("quantity"))
    # with no second row, which column of a merged title holds it is not known
    blind = any(column in (alone if two else groups) for column in counted)
    named = {*of("item"), *of("description"), *of("plain_item")}
    after = rows.get(header_rows[-1] + 1, {})

    def qualified(column: int) -> bool:
        """Whether a title outside the header rows says it counts another thing."""
        if not _digits(after.values()) and _adds(after.get(column, "")):
            return True  # a second title under the first one
        row = header_rows[0] - 1  # up the rows of titles that touch the header
        while (line := rows.get(row)) and not (
            _digits(line.values())
            or any(t.rstrip().endswith(":") for t in line.values())
        ):
            for start, text in line.items():
                wide = area(merged, row, start)
                over = range(wide.min_col, wide.max_col + 1) if wide else [start]
                # over a name too, it is a title of the sheet
                if column in over and not named & set(over) and _adds(text):
                    return True
            row -= 1
        return False

    # A second title under another column, or a merged title with those under it, may
    # make a rival. Beside a delivered quantity, only words that say delivered do.
    others = _DELIVERED if delivered else _COUNTING
    never = _MONEY | _ORDERED | _SENT if delivered else _MONEY  # first titles
    rivals = [  # the first title, and the words that may compete
        (texts.get(column, ""), text)
        for column, text in below.items()
        if column not in grouped and column not in counted
    ] + [
        (texts[column], " ".join([texts[column], *(below.get(n, "") for n in group)]))
        for column, group in groups.items()
        if set(counted).isdisjoint(group)
    ]
    rival = not _digits(below.values()) and any(
        others.intersection(map(_known, _words(text)))
        and not never.intersection(map(_known, _words(first)))
        for first, text in rivals
    )
    # under a merged title of a quantity, a column with no second title may hold it
    split = any(
        (_QUANTITY | _DELIVERED).intersection(map(_known, _words(texts[anchor])))
        and set(counted) & set(group)
        and set(group) - below.keys() - set(counted)
        for anchor, group in groups.items()
    )
    doubt = (
        blind or split or rival or (delivered and again) or any(map(qualified, counted))
    )
    chosen = {
        "item": codes,
        "description": [c for c in of("description") if c not in coded],
        "quantity": [] if doubt else counted,
    }
    letters = {
        key: get_column_letter(found[0])
        if len(found) == 1 and found[0] not in alone | unread
        else None
        for key, found in chosen.items()
    }
    columns = None
    if any(letters.values()):
        columns = SheetColumns(
            item=letters["item"],
            description=letters["description"],
            quantity=letters["quantity"],
            header_rows=header_rows,
        )
    normal = sorted(
        (column, [" ".join(_words(text)) for text in lines])
        for column, lines in titles.items()
    )
    if grouped and not two and not any(c.isdigit() for x in below.values() for c in x):
        normal += [(c, [" ".join(_words(x))]) for c, x in sorted(below.items())]
    # for the fingerprint alone: a number under a merged title may also be a title, as
    # a year or 1 and 2, so only a row that is clearly a line of the table is not one
    line = any(
        _is_plain(cells[top + 1, column].value) for column in below.keys() - grouped
    ) and not any(_names(below.get(column, "")) for column in grouped)
    untold = not (two or line) and any(
        below.keys() & set(group if counts(texts[column]) else group[1:])
        for column, group in groups.items()
    )
    # nor do titles that leave two columns alike: the same ones, or none on a column
    # with cells in a table that has a quantity
    once = {n for anchor in alone for n in groups[anchor][1:]}  # a merged title, once
    told = [str([_words(t) for t in titles[c]]) for c in titles.keys() - once]
    blank_cells = under.keys() - titles.keys() - grouped
    untold = untold or len(set(told)) < len(told)
    if blank_cells and any(counts(t) for lines in titles.values() for t in lines):
        untold = True
    # in each of these cases nothing that a person confirmed may be reused
    digest = hashlib.sha256(json.dumps(normal).encode()).hexdigest()
    fingerprint = "" if untold else digest
    return Layout(header_rows, columns, fingerprint)
