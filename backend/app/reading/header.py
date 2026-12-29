"""The header of a delivery sheet, found by code from its column titles.

The columns are a proposal that a person confirms. In doubt, a column stays empty.
"""

import functools
import hashlib
import importlib
import json
import re
import unicodedata
from collections.abc import Mapping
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
_OTHER = set(  # numbers under these are no count of pieces
    "peso valor preco vlr unitario kg data hora lote ncm cfop validade obs observacao "
    "observacoes medida comprimento largura altura linha seq".split()
)
_SKIPPED = set("do da de o a no n nr num numero".split())
_FILLER = _SKIPPED | set(
    "item itens resumida resumido un und unid cx pc pcs kg".split()
)
_WORDS = _CODE | _DESC | _QUANTITY | _DELIVERED | _ORDERED | _FILLER
_VOCABULARY = sorted(_WORDS)

# A column with one of these titles that holds order numbers is no ordered quantity
_ORDER_KEYS = {"oc", "po", "pedido", "ped compra", "pedido compra", "ordem compra"}
_ORDER = re.compile(r"[A-Za-z]+[-/.]?\d+")


class Layout(NamedTuple):
    header_rows: list[int]
    columns: SheetColumns | None
    fingerprint: str  # of the column titles only; empty with no header


def _words(text: str) -> list[str]:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    return re.findall(r"[a-z0-9]+", plain)


def _key(text: str) -> str:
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


def search(cells: Mapping[At, Cell], merged: Any) -> Layout:
    """The header is the first row that titles two columns, one of them a name.

    A second row belongs to it only under titles merged across columns, so the
    first line of the table cannot move it.
    """
    rows: dict[int, dict[int, str]] = {}
    for (row, column), cell in cells.items():
        rows.setdefault(row, {})[column] = cell.text
    for candidate, texts in sorted(rows.items()):
        roles = [named for text in texts.values() if (named := role(text))]
        if len(roles) >= 2 and {"item", "description", "plain_item"} & set(roles):
            top = candidate
            break
    else:
        return Layout([], None, "")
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
        if _key(lines[-1]) in _ORDER_KEYS
        and any(_ORDER.fullmatch(str(value)) for value in under.get(column, []))
    ]
    # merged titles with no title below: rivals, but their columns are never proposed
    alone = {c for c, group in groups.items() if two and not below.keys() & set(group)}
    roles_of = {
        column: _column_role(lines)
        for column, lines in titles.items()
        if not two or column in below or column not in grouped or column in alone
    }

    def of(wanted: str) -> list[int]:
        return [column for column, found in roles_of.items() if found == wanted]

    def proposable(wanted: str) -> list[int]:
        return [column for column in of(wanted) if column not in alone]

    ordered = [column for column in of("ordered") if column not in orders]
    codes = proposable("item") or [
        c for c in proposable("plain_item") if not _counts_lines(under.get(c, []))
    ]
    unsure = any(
        found is None and _may_count(titles[column], under.get(column, []))
        for column, found in roles_of.items()
    )
    # a second delivered quantity, under a title with an unknown word
    again = any(
        found is None
        and (words := {_known(w) for t in titles[column] for w in _words(t)})
        & _DELIVERED
        and (words & _QUANTITY or any(map(_is_number, under.get(column, []))))
        for column, found in roles_of.items()
    )
    delivered = of("delivered")
    # beside an ordered or unsure column, a bare "quantity" may be either one
    counted = delivered or ([] if ordered or unsure else of("quantity"))
    # with no second row, which column of a merged title holds it is not known
    blind = any(column in (alone if two else groups) for column in counted)
    chosen = {
        "item": codes,
        "description": proposable("description"),
        "quantity": [] if blind or (delivered and again) else counted,
    }
    letters = {
        key: get_column_letter(found[0]) if len(found) == 1 else None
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
    fingerprint = hashlib.sha256(json.dumps(normal).encode()).hexdigest()
    return Layout(header_rows, columns, fingerprint)
