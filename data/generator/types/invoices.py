"""Invoices: DANFE by BrazilFiscalReport, the other layouts by WeasyPrint."""

import json
import shutil
from decimal import Decimal
from pathlib import Path
from typing import Any

import jinja2
import pypdfium2

# brazilfiscalreport, faker and weasyprint are imported where they are used: the
# tests of values_of also run in the backend image, which does not have them
from app.statuses import CHECKS, DocumentType
from app.truth import TruthFile
from generator import common

TEMPLATES = jinja2.Environment(
    loader=jinja2.FileSystemLoader(common.DATA / "templates"),
    autoescape=True,
    trim_blocks=True,
    lstrip_blocks=True,
)
EXTRAS = ("freight", "other_charges", "taxes", "discount")
# The ones each layout prints; a layout that is not here prints none
PRINTS = {"danfe": EXTRAS, "quimica": ("discount",)}
TOTALS = (*EXTRAS, "total")
# A copy takes its page from its source, so any other key would be ignored
COPY_KEYS = set("id copy_of layout about faults expected route status".split())
LINE = ("item", "description", "quantity", "unit_price", "line_total")
OUTCOMES = {"P": "pass", "F": "fail", "C": "cannot_check"}
Row = dict[str, Any]


def lines_of(spec: Row, catalog: Row) -> list[dict[str, str]]:
    raw = spec["lines"]
    lines = []
    for item, quantity, price, *printed in (
        catalog["series"][raw] if isinstance(raw, str) else raw
    ):
        # A fourth value is a line total printed wrong or rounded on purpose
        total = printed[0] if printed else common.money(quantity, price)
        values = (item, catalog["items"][item], quantity, price, total)
        lines.append(dict(zip(LINE, values, strict=True)))
    return lines


def values_of(spec: Row, lines: list[dict[str, str]], parties: Row) -> dict[str, str]:
    """Every value of the invoice, in the form of the truth file."""
    added = str(sum(Decimal(line["line_total"]) for line in lines))
    values = {
        "number": spec["number"],
        "supplier_name": parties["supplier"]["name"],
        "supplier_cnpj": parties["supplier"]["cnpj"],
        "recipient_cnpj": parties["recipient"]["cnpj"],
        "issue_date": spec["issued"],
        "total": spec["total"] or added,
    }
    for name, key in (("due_date", "due"), ("order_number", "order")):
        for position, value in enumerate(spec[key]):
            values[name + (".2" if position else "")] = value
    for key in EXTRAS:
        # The same number elsewhere on the page would pass for a value not shown
        if key in spec and key not in PRINTS.get(spec["layout"], ()):
            message = f"{spec['id']}: the {spec['layout']} layout does not print {key}"
            raise SystemExit(message)
        # A DANFE always has these boxes; elsewhere only what the spec gives
        if key in spec or spec["layout"] == "danfe":
            values[key] = spec.get(key, "0.00")
    for number, line in enumerate(lines, start=1):
        values |= {f"lines.{number}.{key}": value for key, value in line.items()}
    return values


def as_printed(name: str, value: str, danfe: bool) -> str:
    kind = name.removesuffix(".2").rsplit(".", 1)[-1]
    if kind.endswith("_date"):
        return common.br_date(value)
    if kind.endswith("_cnpj"):
        return common.br_cnpj(value)
    if kind in ("quantity", "unit_price") and danfe:
        return common.br_number(value, 4)
    if kind == "quantity":
        return common.br_number(value, 0)
    if kind == "unit_price":
        return common.br_price(value)
    if kind == "line_total" or kind in TOTALS:
        return common.br_number(value, 2)
    return value


def render_weasy(spec: Row, printed: Row, count: int, context: Row, path: Path) -> None:
    from weasyprint import HTML

    lines = [
        {key: printed.get(f"lines.{number}.{key}", "") for key in LINE}
        for number in range(1, count + 1)
    ]
    template = TEMPLATES.get_template(f"{spec['layout']}.html")
    hidden = spec.get("hidden_text")
    html = template.render(context, f=printed, lines=lines, hidden_text=hidden)
    HTML(string=html).write_pdf(path, pdf_identifier=spec["id"].encode())


def render_danfe(
    spec: Row, values: Row, lines: list[dict[str, str]], context: Row, path: Path
) -> None:
    from brazilfiscalreport.danfe import Danfe

    for line in lines:
        line["icms"] = common.money(line["line_total"], "0.18")
    number = int(spec["number"].replace(".", ""))
    year_month = spec["issued"][2:4] + spec["issued"][5:7]
    cnpj = context["supplier"]["cnpj"]
    xml = TEMPLATES.get_template("danfe.xml").render(
        context,
        v=values,
        lines=lines,
        orders=" e ".join(spec["order"]),
        number=number,
        key=f"35{year_month}{cnpj}55001{number:09}1{number:08}0",
        products=sum(Decimal(line["line_total"]) for line in lines),
        icms=sum(Decimal(line["icms"]) for line in lines),
    )
    danfe = Danfe(xml=xml)
    danfe.set_creation_date(common.CREATED)
    danfe.output(str(path))


def fields_of(pdf: Path, values: Row, printed: Row, danfe: bool) -> Row:
    """Finds each printed value in the finished file, or stops."""
    pages = [
        " ".join(page.get_textpage().get_text_bounded().split())
        for page in pypdfium2.PdfDocument(pdf)
    ]
    fields, absent = {}, []
    for name, text in printed.items():
        numbers = list(range(1, len(pages) + 1))
        if name.startswith("lines."):
            item = printed[f"lines.{name.split('.')[1]}.item"]
            numbers = [n for n in numbers if item in pages[n - 1]]
        elif name in TOTALS and not danfe:
            numbers.reverse()  # these layouts put the totals at the end
        page = next((n for n in numbers if text in pages[n - 1]), None)
        if page is None:
            absent.append(f"{name}={text!r}")
        else:
            fields[name] = {"value": values[name], "page": page, "original_text": text}
    if absent:
        raise SystemExit(f"{pdf.name}: not in the PDF: {absent[:12]}\n{pages[0]}")
    return fields


def make(spec: Row, catalog: Row, path: Path) -> Row:
    """Writes one PDF and returns the fields of its truth file."""
    from faker import Faker

    known = {r["cnpj"]: r for r in catalog["suppliers"] + catalog["not_registered"]}
    fake = Faker("pt_BR")
    fake.seed_instance(f"{common.SEED}-{spec['id']}")
    context = {
        "supplier": known[spec["supplier"]],
        "recipient": known.get(spec.get("recipient"), catalog["buyer"]),
        "contact": f"{fake.first_name()} {fake.last_name()}",
    }
    lines = lines_of(spec, catalog)
    values = values_of(spec, lines, context)
    danfe = spec["layout"] == "danfe"
    printed = {
        name: as_printed(name, value, danfe)
        for name, value in values.items()
        if name not in spec.get("hide", [])
    }
    if danfe:
        render_danfe(spec, values, lines, context, path)
    else:
        render_weasy(spec, printed, len(lines), context, path)
    return fields_of(path, values, printed, danfe)


def generate(out: Path, catalog: Row) -> list[dict[str, str]]:
    pdfs, truths = out / "invoices" / "pdf", out / "invoices" / "truth"
    pdfs.mkdir(parents=True, exist_ok=True)
    rules = [rule.value for rule in CHECKS[DocumentType.invoice]]
    arrival = []
    for spec in common.read_json(common.DATA / "invoices" / "specs.json"):
        name = spec["id"]
        if source := spec.get("copy_of"):
            if ignored := ", ".join(sorted(set(spec) - COPY_KEYS)):
                raise SystemExit(f"{name}: a copy does not use {ignored}")
            shutil.copyfile(pdfs / f"{source}.pdf", pdfs / f"{name}.pdf")
            fields = common.read_json(truths / f"{source}.json")["fields"]
        else:
            fields = make(spec, catalog, pdfs / f"{name}.pdf")
        outcomes = [OUTCOMES[letter] for letter in spec["expected"]]
        truth = {
            "type": "invoice",
            "fields": fields,
            "planted_faults": spec["faults"],
            "expected_checks": dict(zip(rules, outcomes, strict=True)),
            "expected_route": spec["route"],
        }
        TruthFile.model_validate_json(json.dumps(truth))
        common.write_json(truths / f"{name}.json", truth)
        status = spec["status"]
        entry = {"document": f"invoices/{name}", "status_when_next_arrives": status}
        arrival.append(entry)
    return arrival
