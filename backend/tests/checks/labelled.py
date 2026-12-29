"""The `Facts` of a labelled document: its truth file and the reference data.

A document is an entry of `data/reference/arrival.json`, `<folder>/<name>`. The
documents before it are its other cases.
"""

import hashlib
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from functools import cache
from pathlib import Path

import openpyxl
import pypdfium2

from app.checks import ContractTerm, Facts, Order, OtherCase, Payable, SupplierFacts
from app.checks.supplier import supplier_of_case
from app.initial_data import LIMITS, PASSAGE, POLICIES_DIR
from app.reading import Reading
from app.schemas.cases import ReadField
from app.statuses import CaseStatus, DocumentType, FieldState, RunStatus
from app.truth import TruthFile
from tests.data import dataset

BUYER = dataset.BUYER
START = datetime(2026, 12, 1, tzinfo=UTC)
LIMIT_VALUES = {code: Decimal(value) for code, value, *_ in LIMITS}


def passage_id(policy: str, section: str) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"{policy} {section}")


PASSAGES = {
    (path.stem, found[1]): passage_id(path.stem, found[1])
    for path in POLICIES_DIR.glob("POL-*.md")
    for line in path.read_text(encoding="utf-8").splitlines()
    if (found := PASSAGE.fullmatch(line.strip()))
}


def entries() -> list[str]:
    return [row["document"] for row in dataset.load("reference/arrival.json")]


def case_id(entry: str) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, entry)


@cache
def truth(entry: str) -> TruthFile:
    folder, name = entry.split("/")
    path = dataset.DATA / folder / "truth" / f"{name}.json"
    return TruthFile.model_validate_json(path.read_text(encoding="utf-8"))


def file_of(entry: str) -> Path:
    folder, name = entry.split("/")
    (path,) = [
        path
        for path in (dataset.DATA / folder).glob(f"*/{name}.*")
        if path.parent.name != "truth"
    ]
    return path


@cache
def pages(path: Path) -> tuple[int, int]:
    """Pages received and read. A page that is only an image is not read."""
    if path.suffix == ".pdf":
        pdf = pypdfium2.PdfDocument(path)
        texts = [page.get_textpage().get_text_bounded().strip() for page in pdf]
        return len(texts), sum(map(bool, texts))
    tabs = len(openpyxl.load_workbook(path, read_only=True).sheetnames)
    return tabs, tabs


def fingerprint(entry: str) -> str:
    return hashlib.sha256(file_of(entry).read_bytes()).hexdigest()


def reading(entry: str) -> Reading:
    received, read = pages(file_of(entry))
    fields = [
        ReadField(
            name=name,
            value=field.value,
            original_text=field.original_text,
            state=FieldState.found,
            page=field.page,
            boxes=None,
            cell=field.cell,
        )
        for name, field in truth(entry).fields.items()
    ]
    return Reading(
        status=RunStatus.done,
        pages_received=received,
        pages_read=read,
        fields=fields,
        hidden_text=[],
        model="truth",
        prompt_version="truth",
        model_calls=[],
    )


def supplier(entry: str) -> SupplierFacts | None:
    known = [
        SupplierFacts(
            cnpj=row["cnpj"], name=row["name"], active=row["status"] == "active"
        )
        for row in dataset.reference("suppliers")
    ]
    return supplier_of_case(reading(entry), truth(entry).type, known, BUYER)


def values(entry: str) -> dict[str, str]:
    return {name: field.value for name, field in truth(entry).fields.items()}


def other_case(entry: str, status: str, received_at: datetime) -> OtherCase:
    found = values(entry)
    known = supplier(entry)
    numbers = sorted(
        {name.split(".")[1] for name in found if "lines." in name}, key=int
    )
    amendment = found.get("amendment_number")
    return OtherCase(
        id=case_id(entry),
        type=truth(entry).type,
        status=CaseStatus(status),
        received_at=received_at,
        fingerprint=fingerprint(entry),
        supplier_cnpj=known.cnpj if known else None,
        number=found.get("number"),
        amendment_number=int(amendment) if amendment else None,
        order_numbers=[
            found[name] for name in ("order_number", "order_number.2") if name in found
        ],
        total=Decimal(found["total"]) if "total" in found else None,
        lines=[
            {
                "item": found.get(f"lines.{n}.item"),
                "quantity": found.get(f"lines.{n}.quantity"),
            }
            for n in numbers
        ],
    )


def order(number: str | None) -> Order | None:
    for row in dataset.reference("purchase_orders"):
        if number and dataset.norm(row["number"]) == dataset.norm(number):
            return Order(
                number=row["number"],
                supplier=row["supplier_cnpj"],
                status=row["status"],
                total=row["total"],
                lines=lines_of("order_lines", row["number"]),
            )
    return None


def lines_of(table: str, order_number: str) -> list[dict[str, str]]:
    return [
        row for row in dataset.reference(table) if row["order_number"] == order_number
    ]


def payables(entry: str) -> list[Payable]:
    """One for each earlier posted invoice of this supplier and number."""
    found, known = values(entry), supplier(entry)
    result = []
    for position, row in enumerate(dataset.load("reference/arrival.json")):
        other = row["document"]
        if other == entry:
            break
        theirs = values(other)
        if not (
            known
            and row["status_when_next_arrives"] == "posted"
            and truth(other).type == DocumentType.invoice
            and supplier(other) == known
            and "number" in found
            and dataset.norm(theirs.get("number", "")) == dataset.norm(found["number"])
        ):
            continue
        due = date.fromisoformat(theirs["due_date"])
        weekend = {5: 2, 6: 1}.get(due.weekday(), 0)  # paid on the Monday
        result.append(
            Payable(
                payable_id=position + 1,
                supplier_cnpj=known.cnpj,
                invoice_number=theirs["number"],
                order_number=theirs.get("order_number"),
                amount=theirs["total"],
                payment_date=due + timedelta(days=weekend),
            )
        )
    return result


def facts(entry: str) -> Facts:
    others = []
    for position, row in enumerate(dataset.load("reference/arrival.json")):
        received_at = START + timedelta(minutes=position)
        if row["document"] == entry:
            break
        others.append(
            other_case(row["document"], row["status_when_next_arrives"], received_at)
        )
    else:
        raise LookupError(f"{entry} is not in arrival.json")

    known = supplier(entry)
    named = order(values(entry).get("order_number"))
    terms = [
        ContractTerm(id=case_id(str(row)), case_id=case_id(str(row)), **row)
        for row in dataset.reference("contract_terms")
        if known and row["supplier_cnpj"] == known.cnpj
    ]
    return Facts(
        case_id=case_id(entry),
        type=truth(entry).type,
        received_at=received_at,
        fingerprint=fingerprint(entry),
        buyer_cnpj=BUYER,
        reading=reading(entry),
        columns_confirmed=True,
        erp_answered=True,
        supplier=known,
        order=named,
        receipts=lines_of("receipts", named.number) if named else [],
        payables=payables(entry),
        other_cases=others,
        contract_terms=terms,
        limits=LIMIT_VALUES,
        passages=PASSAGES,
    )
