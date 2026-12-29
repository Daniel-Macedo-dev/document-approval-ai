"""The supplier of the case, picked from the reading and the ERP supplier list."""

import pytest

from app.checks import SupplierFacts
from app.checks.supplier import supplier_of_case
from app.statuses import DocumentType
from tests.checks.labelled import BUYER
from tests.checks.make import (
    INACTIVE,
    MISSING,
    SUPPLIER,
    UNCLEAR,
    VALE,
    reading,
)

OTHER = SupplierFacts(cnpj="22333444000100", name="Outra Ltda.", active=True)
OURS = SupplierFacts(cnpj=BUYER, name="Nossa Ltda.", active=True)
SHEET = DocumentType.delivery_sheet
NO_CNPJ: dict[str, object] = {"supplier_cnpj": MISSING}


def pick(
    changes: dict[str, object],
    type: DocumentType = DocumentType.invoice,
    known: tuple[SupplierFacts, ...] = (SUPPLIER, OTHER, OURS),
) -> SupplierFacts | None:
    return supplier_of_case(reading(changes), type, list(known), BUYER)


@pytest.mark.parametrize("shown", [VALE, "00.000.014/0001-00"])
def test_the_cnpj_picks_the_supplier_even_when_inactive(shown: str) -> None:
    assert pick({"supplier_cnpj": shown}, known=(OTHER, INACTIVE)) == INACTIVE


@pytest.mark.parametrize(
    "shown", ["00000014000101", "0000001400010", BUYER, UNCLEAR, MISSING]
)
def test_an_invoice_is_never_identified_without_its_cnpj(shown: object) -> None:
    assert pick({"supplier_cnpj": shown}) is None


@pytest.mark.parametrize(
    "shown",
    [
        "Metalúrgica Fictícia do Vale Ltda.",
        "METALURGICA   FICTICIA do vale LTDA.",
        "  metalúrgica fictícia do Vale ltda. ",
    ],
)
def test_a_sheet_without_cnpj_uses_the_name(shown: str) -> None:
    assert pick({**NO_CNPJ, "supplier_name": shown}, SHEET) == SUPPLIER


@pytest.mark.parametrize(
    "changes",
    [
        {**NO_CNPJ, "supplier_name": "Metalúrgica Fictícia"},
        {**NO_CNPJ, "supplier_name": MISSING},
        {**NO_CNPJ, "supplier_name": UNCLEAR},
        {**NO_CNPJ, "supplier_name": "Nossa Ltda."},
        {"supplier_cnpj": UNCLEAR},
    ],
)
def test_a_sheet_is_not_identified_by_a_doubtful_name(
    changes: dict[str, object],
) -> None:
    assert pick(changes, SHEET) is None


def test_a_name_that_two_suppliers_have_identifies_none() -> None:
    twin = SupplierFacts(cnpj="33444555000100", name=SUPPLIER.name, active=True)

    assert pick(NO_CNPJ, SHEET, (SUPPLIER, twin)) is None


@pytest.mark.parametrize(
    "type",
    [DocumentType.invoice, DocumentType.contract, DocumentType.amendment],
)
def test_only_a_sheet_may_use_the_name(type: DocumentType) -> None:
    assert pick(NO_CNPJ, type) is None
