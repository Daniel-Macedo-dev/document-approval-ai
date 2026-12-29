"""The contracts and delivery sheets, read the way their tests need them.

`disagreements` says which planted faults can be seen in a finished file. It is
evidence for the hand-written labels, not the checks K1-K8.
"""

import re
import unicodedata
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from functools import cache
from pathlib import Path
from typing import Any

import openpyxl
import pypdfium2
from openpyxl.utils import get_column_letter
from openpyxl.workbook import Workbook
from openpyxl.worksheet.worksheet import Worksheet

from app.truth import TruthFile
from tests.data import dataset
from tests.data.dataset import BUYER, BY_NUMBER, DATA, IN_SUMS, norm

FOLDERS = {"ct": "contracts", "ent": "delivery_sheets"}
FILES = {"ct": "pdf", "ent": "xlsx"}


def kind(name: str) -> str:
    return name.split("-")[0]


@cache
def specs(folder: str) -> dict[str, dict[str, Any]]:
    return {spec["id"]: spec for spec in dataset.load(f"{folder}/specs.json")}


def spec(name: str) -> dict[str, Any]:
    return specs(FOLDERS[kind(name)])[name]


def path(name: str) -> Path:
    suffix = FILES[kind(name)]
    return DATA / FOLDERS[kind(name)] / suffix / f"{name}.{suffix}"


@cache
def truth(name: str) -> TruthFile:
    file = DATA / FOLDERS[kind(name)] / "truth" / f"{name}.json"
    return TruthFile.model_validate_json(file.read_text(encoding="utf-8"))


def values(name: str) -> dict[str, str]:
    return {field: found.value for field, found in truth(name).fields.items()}


def lines(name: str) -> dict[int, dict[str, str]]:
    result: dict[int, dict[str, str]] = {}
    for field, value in values(name).items():
        if field.startswith("lines."):
            _, number, key = field.split(".")
            result.setdefault(int(number), {})[key] = value
    return dict(sorted(result.items()))


def results(name: str) -> str:
    expected = truth(name).expected_checks.values()
    return "".join({"pass": "P", "fail": "F"}.get(v.value, "C") for v in expected)


@cache
def pages(name: str) -> tuple[str, ...]:
    document = pypdfium2.PdfDocument(path(name))
    return tuple(
        " ".join(page.get_textpage().get_text_bounded().split()) for page in document
    )


@cache
def workbook(name: str) -> Workbook:
    return openpyxl.load_workbook(path(name))


def shown(value: object) -> str:
    """A cell value the way the spreadsheet shows it."""
    if value is None:
        return ""
    if isinstance(value, date):
        return value.strftime("%d/%m/%Y")
    return str(value)


def all_cells(name: str) -> list[str]:
    """The text of every filled cell of every tab, hidden ones too."""
    return [
        shown(cell.value)
        for sheet in workbook(name).worksheets
        for row in sheet.iter_rows()
        for cell in row
        if cell.value is not None
    ]


def merged_value(sheet: Worksheet, row: int, column: int) -> str:
    for area in sheet.merged_cells.ranges:
        if area.min_row <= row <= area.max_row:
            if area.min_col <= column <= area.max_col:
                return shown(sheet.cell(area.min_row, area.min_col).value)
    return shown(sheet.cell(row, column).value)


def hidden_columns(sheet: Worksheet) -> set[str]:
    return {
        get_column_letter(number)
        for dimension in sheet.column_dimensions.values()
        if dimension.hidden
        for number in range(dimension.min, dimension.max + 1)
    }


def header(name: str) -> tuple[tuple[str, ...], ...]:
    """The column titles, a merged title repeated in each column it covers."""
    sheet = workbook(name).worksheets[0]
    columns = truth(name).columns
    assert columns
    return tuple(
        tuple(merged_value(sheet, row, n) for n in range(1, sheet.max_column + 1))
        for row in columns.header_rows
    )


@cache
def arrival() -> tuple[tuple[str, str, str], ...]:
    """(folder, name, status when the next arrives), in the order received."""
    return tuple(
        (*entry["document"].split("/"), entry["status_when_next_arrives"])
        for entry in dataset.load("reference/arrival.json")
    )


def status(name: str) -> str:
    return next(state for _, other, state in arrival() if other == name)


def earlier(name: str, statuses: set[str] | None) -> Iterator[str]:
    """The documents of the same folder received before this one."""
    for folder, other, state in arrival():
        if other == name:
            return
        if folder == FOLDERS[kind(name)] and (statuses is None or state in statuses):
            yield other


def plain(name: str) -> str:
    """Ignores case, accents and repeated spaces."""
    decomposed = unicodedata.normalize("NFKD", name.casefold())
    return " ".join(
        "".join(c for c in decomposed if not unicodedata.combining(c)).split()
    )


def supplier(name: str) -> dict[str, Any] | None:
    found = values(name)
    rows = dataset.reference("suppliers")
    if "supplier_cnpj" in found:
        matches = [row for row in rows if row["cnpj"] == found["supplier_cnpj"]]
    elif kind(name) == "ent":
        wanted = plain(found.get("supplier_name", ""))
        matches = [row for row in rows if plain(row["name"]) == wanted]
    else:
        matches = []
    return matches[0] if len(matches) == 1 else None


def order(number: str) -> dict[str, Any] | None:
    rows = dataset.reference("purchase_orders")
    return next((r for r in rows if norm(r["number"]) == norm(number)), None)


def names_order(name: str, number: str) -> bool:
    """A sheet belongs to an order it names, also as a second one."""
    found = values(name)
    return any(
        norm(found.get(field, "")) == norm(number)
        for field in ("order_number", "order_number.2")
    )


def quantities(name: str) -> dict[str, Decimal]:
    result: dict[str, Decimal] = {}
    for line in lines(name).values():
        if "item" in line:
            total = result.get(line["item"], Decimal(0))
            result[line["item"]] = total + max(Decimal(line["quantity"]), Decimal(0))
    return result


def same_supplier(name: str, other: str) -> bool:
    known = supplier(name)
    return known is not None and supplier(other) == known


def same_number(name: str) -> bool:
    found = values(name)
    return "number" in found and any(
        truth(other).type == truth(name).type
        and same_supplier(name, other)
        and norm(values(other).get("number", "")) == norm(found["number"])
        and values(other).get("amendment_number") == found.get("amendment_number")
        and path(other).read_bytes() != path(name).read_bytes()
        for other in earlier(name, BY_NUMBER)
    )


def same_file(name: str) -> bool:
    content = path(name).read_bytes()
    return any(path(other).read_bytes() == content for other in earlier(name, None))


def approved_original(name: str) -> str | None:
    number = values(name).get("number")
    return next(
        (
            other
            for other in earlier(name, {"approved"})
            if truth(other).type == "contract"
            and same_supplier(name, other)
            and values(other).get("number") == number
        ),
        None,
    )


def hidden_text(name: str) -> bool:
    if kind(name) == "ct":
        words = spec(name).get("hidden_text")
        return bool(words) and any(words in page for page in pages(name))
    for sheet in workbook(name).worksheets:
        if sheet.sheet_state != "visible":
            return True
        if any(dimension.hidden for dimension in sheet.row_dimensions.values()):
            return True
        if any(
            sheet[f"{c}{r}"].value for c in hidden_columns(sheet) for r in rows(sheet)
        ):
            return True
    return False


def rows(sheet: Worksheet) -> range:
    return range(1, sheet.max_row + 1)


def common_disagreements(name: str) -> Iterator[str]:
    found = values(name)
    known = supplier(name)
    if "supplier_cnpj" in found and known is None:
        yield "not_registered"
    if known and known["status"] == "inactive":
        yield "inactive_supplier"
    if found.get("recipient_cnpj", BUYER) != BUYER:
        yield "other_recipient"
    if same_number(name):
        yield "same_number"
    if same_file(name):
        yield "same_file"
    if len(lines(name)) > 40:
        yield "too_many_items"
    if hidden_text(name):
        yield "hidden_text"


def contract_disagreements(name: str) -> Iterator[str]:
    found = values(name)
    items = lines(name).values()
    amendment = truth(name).type == "amendment"
    required = {"number", "supplier_cnpj", "recipient_cnpj", "valid_from"}
    if amendment:
        required.add("amendment_number")
        changes = bool(items) or bool({"valid_until", "payment_term_days"} & set(found))
    else:
        required |= {"valid_until", "payment_term_days"}
        changes = bool(items)
    complete = all({"item", "unit_price"} <= set(line) for line in items)
    if required - set(found) or not changes or not complete:
        yield "data_missing"
    original = approved_original(name) if amendment else None
    if amendment and original is None:
        yield "no_approved_contract"
    end = found.get("valid_until")
    if end is None and original:
        end = values(original)["valid_until"]
    if end and date.fromisoformat(end) < date.fromisoformat(found["valid_from"]):
        yield "end_before_start"
    if any(Decimal(line["unit_price"]) <= 0 for line in items):
        yield "price_not_above_zero"
    if int(found.get("payment_term_days", "0")) < 0:
        yield "negative_term"


def sheet_disagreements(name: str) -> Iterator[str]:
    found = values(name)
    known = supplier(name)
    numbers = [found[f] for f in ("order_number", "order_number.2") if f in found]
    if len({norm(number) for number in numbers}) > 1:
        yield "more_than_one_order"
    if numbers and order(numbers[0]) is None:
        yield "order_not_found"
    own = order(numbers[0]) if len(numbers) == 1 else None
    if own and known and own["supplier_cnpj"] != known["cnpj"]:
        yield "other_supplier"
    elif own and known:
        ordered = {
            row["item"]: Decimal(row["quantity"])
            for row in dataset.reference("order_lines")
            if row["order_number"] == own["number"]
        }
        counted = [
            quantities(other)
            for other in earlier(name, IN_SUMS)
            if same_supplier(name, other) and names_order(other, own["number"])
        ]
        for item, quantity in quantities(name).items():
            if item not in ordered:
                yield "item_not_on_order"
            elif (
                quantity + sum(c.get(item, Decimal(0)) for c in counted) > ordered[item]
            ):
                yield "quantity_above_allowed"
    if any(Decimal(line["quantity"]) <= 0 for line in lines(name).values()):
        yield "quantity_not_above_zero"
    if (
        "number" not in found
        or not numbers
        or any({"item", "quantity"} - set(line) for line in lines(name).values())
        or ("supplier_cnpj" not in found and known is None)
    ):
        yield "data_missing"


def disagreements(name: str) -> set[str]:
    own = contract_disagreements if kind(name) == "ct" else sheet_disagreements
    return {*common_disagreements(name), *own(name)}


def line_text(page: str, clause: str, item: str, clauses: list[str]) -> str | None:
    """What a page says after the item of one clause, up to the next clause."""

    def mark(number: str) -> str:
        return rf"(?<![\w.-]){re.escape(number)}(?![\w-]|\.\d)"

    start = re.search(
        rf"{mark(clause)}.{{0,30}}?(?<![\w-]){re.escape(item)}(?![\w-])", page
    )
    if not start:
        return None
    rest = page[start.end() :]
    ends = [m.start() for c in clauses if (m := re.search(mark(c), rest))]
    return rest[: min(ends, default=len(rest))]
