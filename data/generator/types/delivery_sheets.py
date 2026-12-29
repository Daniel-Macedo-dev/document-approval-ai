"""Delivery sheets: openpyxl workbooks in the header forms of templates/sheets.json."""

import io
import re
import zipfile
from datetime import date
from pathlib import Path
from typing import Any

import openpyxl
from faker import Faker
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from app.statuses import DocumentType
from generator import common
from generator.types.contracts import write_truth
from generator.types.invoices import TEMPLATES

COUNTS = ("{quantity}", "{ordered}", "{invoiced}")
BOX = Border(*[Side(style="thin", color="9AA0A6")] * 4)
FONT = {"name": "Calibri", "size": 11}
Row = dict[str, Any]


def lines_of(spec: Row, catalog: Row) -> list[Row]:
    raw = spec["lines"]
    if isinstance(raw, str):  # a series of the catalog, delivered as ordered
        raw = [line[:2] for line in catalog["series"][raw]]
    ordered = {(o["number"], i): q for o in catalog["orders"] for i, q, _ in o["lines"]}
    lines = []
    for item, quantity, *other in raw:
        order = other[0] if other else spec["order"][0]
        line = {"item": item, "quantity": quantity, "order": order}
        line["description"] = catalog["items"][item]
        line["ordered"] = ordered.get((order, item), "")
        line["invoiced"] = spec.get("invoiced", {}).get(item, "")
        lines.append(line)
    return lines


def write_row(sheet: Worksheet, cells: list[str], texts: Row, width: int) -> Row:
    """Writes the next row; returns the cell of each placeholder that was filled."""
    row = sheet.max_row + 1 if sheet["A1"].value else 1
    found: Row = {}
    if not cells:
        sheet.cell(row, 1, "")
        return found
    for column, template in enumerate(cells, start=1):
        names = re.findall(r"\{(\w+)\}", template)
        if any(texts.get(name) is None for name in names):
            continue  # a value the sheet does not show
        cell = sheet.cell(row, column, template.format(**texts))
        cell.font = Font(**FONT, bold=template.endswith(":"))
        if template in COUNTS:
            cell.value = int(cell.value) if cell.value else None
        if template == "{delivered_on}":
            cell.value = date.fromisoformat(texts["iso_date"])
            cell.number_format = "DD/MM/YYYY"
            cell.alignment = Alignment(horizontal="left")
        found |= dict.fromkeys(names, cell.coordinate)
    if len(cells) < width:  # the last cell takes the rest of the row
        sheet.merge_cells(None, row, len(cells), row, width)
    return found


def write_header(sheet: Worksheet, header: list[list[str]], colour: str) -> list[int]:
    """One or two rows of titles; null is joined to the title on its left."""
    rows = []
    for titles in header:
        row = sheet.max_row + 1
        rows.append(row)
        for column, title in enumerate(titles, start=1):
            cell = sheet.cell(row, column, title)
            cell.font = Font(**FONT, bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor=colour)
            cell.border, cell.alignment = BOX, Alignment(horizontal="center")
        starts = [n for n, title in enumerate(titles, start=1) if title is not None]
        for start, after in zip(starts, [*starts[1:], len(titles) + 1], strict=True):
            if after - start > 1:
                sheet.merge_cells(None, row, start, row, after - 1)
    return rows


def fill_sheet(
    sheet: Worksheet, form: Row, spec: Row, texts: Row, lines: list[Row]
) -> tuple[Row, Row]:
    """The main tab. Returns the truth fields and where the lines are."""
    width, fields = len(form["widths"]), {}
    values = {
        "number": spec["number"],
        "supplier_name": texts["supplier_name"],
        "supplier_cnpj": spec["supplier"],
        "recipient_cnpj": re.sub(r"\D", "", texts["recipient_cnpj"] or ""),
        "order_number": spec["order"][0],
        "delivered_on": spec["delivered"],
    }

    def record(name: str, value: str, text: str, cell: str) -> None:
        field = {"value": value, "page": 1, "original_text": text, "cell": cell}
        fields.setdefault(name, field)

    for cells in form["top"]:
        if spec.get("recipient") or "{recipient_cnpj}" not in cells:
            for name, cell in write_row(sheet, cells, texts, width).items():
                if name in values:
                    record(name, values[name], texts[name], cell)
    sheet["A1"].font = Font(name="Calibri", size=14, bold=True, color=form["colour"])
    header_rows = write_header(sheet, form["header"], form["colour"])

    for number, line in enumerate(lines, start=1):
        hidden = {
            k: None for k in line if f"lines.{number}.{k}" in spec.get("hide", [])
        }
        found = write_row(sheet, form["line"], texts | line | hidden, width)
        for column in range(1, width + 1):
            sheet.cell(sheet.max_row, column).border = BOX
        for key in ("item", "description", "quantity"):
            if key in found:
                record(f"lines.{number}.{key}", line[key], line[key], found[key])
        if "order" in found:  # a column of orders: a second one is a second order
            name = "order_number" + (".2" if line["order"] != spec["order"][0] else "")
            record(name, line["order"], line["order"], found["order"])

    note = spec.get("visible_order")
    for cells in [*form["bottom"], *([[], [note]] if note else [])]:
        write_row(sheet, cells, texts, width)
    columns = {
        key: get_column_letter(form["line"].index(f"{{{key}}}") + 1)
        for key in ("item", "description", "quantity")
    }
    return fields, columns | {"header_rows": header_rows}


def save(book: openpyxl.Workbook, path: Path) -> None:
    """Saves with fixed dates, so that two runs give equal bytes."""
    book.properties.created = common.CREATED.replace(tzinfo=None)
    buffer = io.BytesIO()
    book.save(buffer)
    stamp = common.CREATED.strftime("%Y-%m-%dT%H:%M:%SZ").encode()
    with zipfile.ZipFile(buffer) as source, zipfile.ZipFile(path, "w") as target:
        for name in source.namelist():
            content = source.read(name)
            if name == "docProps/core.xml":  # openpyxl writes the time of saving
                pattern = rb"(<dcterms:modified[^>]*>)[^<]*"
                content = re.sub(pattern, rb"\g<1>" + stamp, content)
            info = zipfile.ZipInfo(name, common.CREATED.timetuple()[:6])
            info.compress_type = zipfile.ZIP_DEFLATED
            target.writestr(info, content)


def make(spec: Row, catalog: Row, form: Row, path: Path) -> tuple[Row, Row]:
    """Writes one workbook and returns the fields and columns of its truth file."""
    supplier = next(r for r in catalog["suppliers"] if r["cnpj"] == spec["supplier"])
    fake = Faker("pt_BR")
    fake.seed_instance(f"{common.SEED}-{spec['id']}")
    street, _, city, state, _ = supplier["place"]
    texts = {
        "number": spec["number"],
        "supplier_name": spec.get("name", supplier["name"]),
        "supplier_cnpj": common.br_cnpj(supplier["cnpj"]),
        "recipient_cnpj": common.br_cnpj(catalog["buyer"]["cnpj"]),
        "order_number": spec["order"][0],
        "delivered_on": common.br_date(spec["delivered"]),
        "iso_date": spec["delivered"],
        "address": f"{street} · {city}/{state}",
        "buyer": catalog["buyer"]["name"],
        "contact": f"{fake.first_name()} {fake.last_name()}",
    }
    texts |= dict.fromkeys(spec.get("hide", []))
    book = openpyxl.Workbook()
    sheet = book.worksheets[0]
    sheet.title = form["tab"]
    for number, width in enumerate(form["widths"], start=1):
        dimension = sheet.column_dimensions[get_column_letter(number)]
        dimension.width, dimension.hidden = width, number in form.get("hidden", [])
    fields, columns = fill_sheet(sheet, form, spec, texts, lines_of(spec, catalog))
    if extra := form.get("extra"):
        other = book.create_sheet(extra["tab"])
        other.column_dimensions["A"].width = 60
        for text in extra["rows"]:
            other.append([text])
    save(book, path)
    return fields, columns


def preview(path: Path) -> list[str]:
    """One HTML grid per visible tab, as a spreadsheet program shows it."""
    grids = []
    for sheet in openpyxl.load_workbook(path).worksheets:
        if sheet.sheet_state != "visible":
            continue
        widths = {}
        for number in range(1, sheet.max_column + 1):
            dimension = sheet.column_dimensions[get_column_letter(number)]
            if not dimension.hidden:
                widths[number] = int(dimension.width * 7 + 5)
        spans, covered = {}, set()
        for area in sheet.merged_cells.ranges:
            anchor = (area.min_row, area.min_col)
            spans[anchor] = sum(area.min_col <= c <= area.max_col for c in widths)
            covered |= set(area.cells) - {anchor}
        page = TEMPLATES.get_template("grid.html")
        grids.append(
            page.render(sheet=sheet, widths=widths, spans=spans, covered=covered)
        )
    return grids


def generate(out: Path, catalog: Row) -> list[dict[str, str]]:
    folder = out / "delivery_sheets"
    (folder / "xlsx").mkdir(parents=True, exist_ok=True)
    forms = common.read_json(common.DATA / "templates" / "sheets.json")
    arrival = []
    for spec in common.read_json(common.DATA / "delivery_sheets" / "specs.json"):
        path = folder / "xlsx" / f"{spec['id']}.xlsx"
        fields, columns = make(spec, catalog, forms[spec["form"]], path)
        kind = DocumentType.delivery_sheet
        arrival.append(write_truth(folder, kind, spec, fields, columns=columns))
    return arrival
