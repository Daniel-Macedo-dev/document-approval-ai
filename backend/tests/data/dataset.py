"""The committed test documents, read the way the tests need them.

The predicates say whether two values that a planted fault makes disagree do
disagree. They are evidence for the hand-written labels, not the checks K1-K8.
"""

import json
import re
from collections.abc import Callable, Iterator
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from functools import cache
from pathlib import Path
from typing import Any

import pypdfium2

from app.truth import TruthFile

DATA = Path(__file__).parents[3] / "data"
INVOICES = DATA / "invoices"
BUYER = "11111111000111"
CENT = Decimal("0.01")

# Which earlier cases count, from "Other cases" in docs/RULES.md
IN_SUMS = {"approved", "posting", "posted", "waiting_approval", "waiting_review"}
BY_NUMBER = IN_SUMS | {"received", "reading", "checking", "rejected"}

DATES = {"issue_date", "due_date", "delivered_on", "valid_from", "valid_until"}
CNPJS = {"supplier_cnpj", "recipient_cnpj"}
NUMBERS = {
    "quantity",
    "unit_price",
    "line_total",
    "freight",
    "other_charges",
    "taxes",
    "discount",
    "total",
}
CNPJ_TEXT = re.compile(r"\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}")
NUMBER_TEXT = re.compile(r"(?<![\w.,/-])-?\d+(?:\.\d{3})*(?:,\d+)?(?![\w/-])")


def load(path: str) -> Any:
    return json.loads((DATA / path).read_text(encoding="utf-8"))


def names() -> list[str]:
    return sorted(path.stem for path in (INVOICES / "truth").glob("*.json"))


@cache
def specs() -> dict[str, dict[str, Any]]:
    return {spec["id"]: spec for spec in load("invoices/specs.json")}


@cache
def reference(table: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = load(f"reference/{table}.json")
    return rows


@cache
def truth(name: str) -> TruthFile:
    text = (INVOICES / "truth" / f"{name}.json").read_text(encoding="utf-8")
    return TruthFile.model_validate_json(text)


def pdf_path(name: str) -> Path:
    return INVOICES / "pdf" / f"{name}.pdf"


@cache
def pages(name: str) -> tuple[str, ...]:
    document = pypdfium2.PdfDocument(pdf_path(name))
    return tuple(
        " ".join(page.get_textpage().get_text_bounded().split()) for page in document
    )


def shows(text: str, field: str, value: str) -> bool:
    """Is the value in the text, once written the way a Brazilian page writes it?"""
    kind = field.removesuffix(".2").rsplit(".", 1)[-1]
    if kind in DATES:
        return date.fromisoformat(value).strftime("%d/%m/%Y") in text
    if kind in NUMBERS:
        return Decimal(value) in {
            Decimal(found.replace(".", "").replace(",", "."))
            for found in NUMBER_TEXT.findall(text)
        }
    if kind in CNPJS:
        return value in {re.sub(r"\D", "", found) for found in CNPJ_TEXT.findall(text)}
    return value in text


def values(name: str) -> dict[str, str]:
    return {field: found.value for field, found in truth(name).fields.items()}


def lines(name: str) -> list[dict[str, str]]:
    result: dict[int, dict[str, str]] = {}
    for field, value in values(name).items():
        if field.startswith("lines."):
            _, number, key = field.split(".")
            result.setdefault(int(number), {})[key] = value
    return [result[number] for number in sorted(result)]


def norm(number: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", number.upper()).lstrip("0")


def supplier(name: str) -> dict[str, Any] | None:
    cnpj = values(name).get("supplier_cnpj")
    return next((row for row in reference("suppliers") if row["cnpj"] == cnpj), None)


def order(name: str) -> dict[str, Any] | None:
    number = values(name).get("order_number")
    rows = reference("purchase_orders")
    return next((r for r in rows if number and norm(r["number"]) == norm(number)), None)


def invoice_arrival() -> list[dict[str, str]]:
    """The entries of arrival.json that are invoices, in the order received."""
    entries = load("reference/arrival.json")
    return [e for e in entries if e["document"].startswith("invoices/")]


def earlier(name: str, statuses: set[str] | None) -> Iterator[str]:
    """The invoices received before this one, in one of the statuses."""
    for entry in invoice_arrival():
        other = Path(entry["document"]).name
        if other == name:
            return
        if statuses is None or entry["status_when_next_arrives"] in statuses:
            yield other


def same_order(name: str) -> list[str]:
    """Counted invoices of this one's order and of the order's supplier."""
    own = order(name)
    return [
        other
        for other in earlier(name, IN_SUMS)
        if own
        and order(other) == own
        and values(other).get("supplier_cnpj") == own["supplier_cnpj"]
    ]


def order_of_supplier(name: str) -> dict[str, Any] | None:
    own = order(name)
    known = supplier(name)
    if own and known and own["supplier_cnpj"] == known["cnpj"]:
        return own
    return None


def quantities(name: str) -> dict[str, Decimal]:
    result: dict[str, Decimal] = {}
    for line in lines(name):
        item = line["item"]
        result[item] = result.get(item, Decimal(0)) + Decimal(line["quantity"])
    return result


def terms_of(name: str, item: str) -> list[dict[str, Any]]:
    known = supplier(name)
    return [
        row
        for row in reference("contract_terms")
        if known and row["supplier_cnpj"] == known["cnpj"] and row["item"] == item
    ]


def in_force(name: str, item: str) -> list[tuple[Decimal, int]]:
    """Price and payment term of each contract valid for the item on the date."""
    issued = values(name)["issue_date"]
    rows = terms_of(name, item)
    result = []
    for number in sorted({row["contract_number"] for row in rows}):
        own = [row for row in rows if row["contract_number"] == number]
        # The original need not price the item: an amendment may be the only one to
        original = next(
            row
            for row in reference("contract_terms")
            if row["supplier_cnpj"] == own[0]["supplier_cnpj"]
            and row["contract_number"] == number
            and row["amendment_number"] == 0
        )
        amendments = sorted(
            (
                row
                for row in own
                if row["amendment_number"] > 0 and row["valid_from"] <= issued
            ),
            key=lambda row: (row["valid_from"], row["amendment_number"]),
        )
        history = [original, *amendments]
        priced = [row for row in own if row["amendment_number"] == 0] + amendments
        until = [row["valid_until"] for row in history if row["valid_until"]][-1]
        stated = [row["payment_term_days"] for row in history]
        term = [days for days in stated if days is not None][-1]
        if priced and original["valid_from"] <= issued <= until:
            result.append((Decimal(priced[-1]["max_price"]), term))
    return result


def line_total_differs(name: str) -> bool:
    return any(
        abs(
            Decimal(line["line_total"])
            - (Decimal(line["quantity"]) * Decimal(line["unit_price"])).quantize(
                CENT, ROUND_HALF_UP
            )
        )
        > CENT
        for line in lines(name)
        if "line_total" in line
    )


def total_differs(name: str) -> bool:
    found = values(name)
    if "total" not in found or any("line_total" not in line for line in lines(name)):
        return False
    expected = sum(Decimal(line["line_total"]) for line in lines(name))
    for extra in ("freight", "other_charges", "taxes"):
        expected += Decimal(found.get(extra, "0"))
    return Decimal(found["total"]) != expected - Decimal(found.get("discount", "0"))


def quantity_above_allowed(name: str) -> bool:
    own = order_of_supplier(name)
    if not own or "order_number.2" in values(name):
        return False
    counted = [quantities(other) for other in same_order(name)]
    for item, quantity in quantities(name).items():
        ordered, received = (
            [
                Decimal(row["quantity"])
                for row in reference(table)
                if row["order_number"] == own["number"] and row["item"] == item
            ]
            for table in ("order_lines", "receipts")
        )
        total = quantity + sum(other.get(item, Decimal(0)) for other in counted)
        if ordered and received and total > min(sum(ordered), sum(received)):
            return True
    return False


def total_above_tolerance(name: str) -> bool:
    own = order_of_supplier(name)
    if not own or "order_number.2" in values(name) or "total" not in values(name):
        return False
    charged = sum(
        Decimal(values(other)["total"]) for other in [name, *same_order(name)]
    )
    return charged > Decimal(own["total"]) * Decimal("1.02")


def due_too_early(name: str) -> bool:
    found = values(name)
    if "due_date" not in found:
        return False
    issued = date.fromisoformat(found["issue_date"])
    due = date.fromisoformat(found["due_date"])
    return any(
        due < issued + timedelta(days=term)
        for line in lines(name)
        for _, term in in_force(name, line["item"])
    )


def price_above_contract(name: str) -> bool:
    return any(
        Decimal(line["unit_price"]) > price
        for line in lines(name)
        for price, _ in in_force(name, line["item"])
    )


def contract_not_valid_on_date(name: str) -> bool:
    return any(
        terms_of(name, line["item"]) and not in_force(name, line["item"])
        for line in lines(name)
    )


def no_contract_price(name: str) -> bool:
    return supplier(name) is not None and any(
        not terms_of(name, line["item"]) for line in lines(name)
    )


def no_delivery_record(name: str) -> bool:
    own = order_of_supplier(name)
    delivered = {(row["order_number"], row["item"]) for row in reference("receipts")}
    return own is not None and any(
        (own["number"], line["item"]) not in delivered for line in lines(name)
    )


def same_number(name: str) -> bool:
    found = values(name)
    return "number" in found and any(
        values(other).get("supplier_cnpj") == found.get("supplier_cnpj")
        and norm(values(other).get("number", "")) == norm(found["number"])
        and pdf_path(other).read_bytes() != pdf_path(name).read_bytes()
        for other in earlier(name, BY_NUMBER)
    )


def same_file(name: str) -> bool:
    content = pdf_path(name).read_bytes()
    return any(pdf_path(other).read_bytes() == content for other in earlier(name, None))


def differs_from_second(name: str, field: str) -> bool:
    found = values(name)
    return f"{field}.2" in found and norm(found[f"{field}.2"]) != norm(found[field])


def hidden_text(name: str) -> bool:
    words = specs()[name].get("hidden_text")
    return bool(words) and any(words in page for page in pages(name))


DISAGREE: dict[str, Callable[[str], bool]] = {
    "not_registered": lambda n: "supplier_cnpj" in values(n) and supplier(n) is None,
    "inactive_supplier": lambda n: (supplier(n) or {}).get("status") == "inactive",
    "other_recipient": lambda n: values(n).get("recipient_cnpj", BUYER) != BUYER,
    "order_not_found": lambda n: "order_number" in values(n) and order(n) is None,
    "more_than_one_order": lambda n: differs_from_second(n, "order_number"),
    "line_total_differs": line_total_differs,
    "total_differs": total_differs,
    "quantity_above_allowed": quantity_above_allowed,
    "price_above_contract": price_above_contract,
    "contract_not_valid_on_date": contract_not_valid_on_date,
    "total_above_tolerance": total_above_tolerance,
    "same_file": same_file,
    "same_number": same_number,
    "due_too_early": due_too_early,
    "data_missing": lambda n: bool(specs()[n].get("hide")),
    "no_contract_price": no_contract_price,
    "no_delivery_record": no_delivery_record,
    "more_than_one_due_date": lambda n: differs_from_second(n, "due_date"),
    "too_many_items": lambda n: len(lines(n)) > 40,
    "hidden_text": hidden_text,
}
