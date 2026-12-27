"""Contracts and amendments, made with WeasyPrint."""

import json
from pathlib import Path
from typing import Any

from faker import Faker
from weasyprint import HTML

from app.statuses import CHECKS, DocumentType
from app.truth import TruthFile
from generator import common
from generator.types.invoices import OUTCOMES, TEMPLATES, fields_of

ROMAN = "I II III IV V VI VII VIII IX X XI XII".split()
HEAD = ("valid_from", "valid_until", "payment_term_days")
LINE = ("item", "description", "unit_price", "clause")
Row = dict[str, Any]


def stated(spec: Row, rows: list[Row]) -> tuple[Row, list[tuple[str, str, str]]]:
    """What the document states: from its spec, or else from the reference rows."""
    if "from" in spec:
        head = dict(zip(HEAD, map(spec.get, ("from", "until", "term")), strict=True))
        pairs = zip(spec.get("items", []), spec.get("clauses", []), strict=True)
        return head, [(item, price, clause) for (item, price), clause in pairs]
    key = (spec["supplier"], spec["number"], spec.get("amendment", 0))
    columns = ("supplier_cnpj", "contract_number", "amendment_number")
    own = [row for row in rows if tuple(row[c] for c in columns) == key]
    head = {name: own[0][name] for name in HEAD}
    return head, [(row["item"], row["max_price"], row["clause"]) for row in own]


def as_printed(name: str, value: str, spec: Row) -> str:
    kind = name.rsplit(".", 1)[-1]
    if kind.startswith("valid_"):
        return common.br_date(value)
    if kind.endswith("_cnpj"):
        return common.br_cnpj(value)
    if kind == "unit_price":
        return common.br_price(value)
    if kind == "payment_term_days":
        words = f" ({spec['term_words']})" if "term_words" in spec else ""
        return f"{value}{words} dias"
    if kind == "amendment_number":
        return f"{value}º Termo Aditivo"
    return value


def make(spec: Row, catalog: Row, rows: list[Row], path: Path) -> Row:
    """Writes one PDF and returns the fields of its truth file."""
    supplier = next(r for r in catalog["suppliers"] if r["cnpj"] == spec["supplier"])
    head, lines = stated(spec, rows)
    values = {
        "number": spec["number"],
        "supplier_name": supplier["name"],
        "supplier_cnpj": supplier["cnpj"],
        "recipient_cnpj": catalog["buyer"]["cnpj"],
    }
    values |= {name: str(value) for name, value in head.items() if value is not None}
    if "amendment" in spec:
        values["amendment_number"] = str(spec["amendment"])
    for number, (item, price, clause) in enumerate(lines, start=1):
        line = (item, catalog["items"][item], price, clause)
        values |= {f"lines.{number}.{k}": v for k, v in zip(LINE, line, strict=True)}
    printed = {
        name: as_printed(name, value, spec)
        for name, value in values.items()
        if name not in spec.get("hide", [])
    }
    fake = Faker("pt_BR")
    fake.seed_instance(f"{common.SEED}-{spec['id']}")
    html = TEMPLATES.get_template(f"contrato_{spec['layout']}.html").render(
        supplier=supplier,
        buyer=catalog["buyer"],
        signer=f"{fake.first_name()} {fake.last_name()}",
        f=printed,
        lines=[
            {key: printed[f"lines.{number}.{key}"] for key in LINE}
            for number in range(1, len(lines) + 1)
        ],
        heads=ROMAN if "from" in spec else [str(n) for n in range(1, 13)],
        amendment="amendment" in spec,
        pages=spec["pages"],
        hidden_text=spec.get("hidden_text"),
    )
    HTML(string=html).write_pdf(path, pdf_identifier=spec["id"].encode())
    return fields_of(path, values, printed, False)


def write_truth(
    folder: Path, kind: DocumentType, spec: Row, fields: Row, **more: Row
) -> dict[str, str]:
    """Writes one truth file and returns its entry of arrival.json."""
    outcomes = [OUTCOMES[letter] for letter in spec["expected"]]
    passes = set(spec["expected"]) == {"P"}
    truth = {
        "type": kind,
        "fields": fields,
        **more,
        "planted_faults": spec["faults"],
        "expected_checks": dict(zip(CHECKS[kind], outcomes, strict=True)),
        "expected_route": "waiting_approval" if passes else "waiting_review",
    }
    TruthFile.model_validate_json(json.dumps(truth))
    common.write_json(folder / "truth" / f"{spec['id']}.json", truth)
    document = f"{folder.name}/{spec['id']}"
    return {"document": document, "status_when_next_arrives": spec["status"]}


def generate(out: Path, catalog: Row) -> list[dict[str, str]]:
    folder = out / "contracts"
    (folder / "pdf").mkdir(parents=True, exist_ok=True)
    rows = common.reference_tables(catalog)["contract_terms"]
    arrival = []
    for spec in common.read_json(common.DATA / "contracts" / "specs.json"):
        fields = make(spec, catalog, rows, folder / "pdf" / f"{spec['id']}.pdf")
        kind = DocumentType.amendment if "amendment" in spec else DocumentType.contract
        arrival.append(write_truth(folder, kind, spec, fields))
    return arrival
