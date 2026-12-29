"""The supplier of the case (docs/RULES.md, "Supplier of the case" and K1)."""

import unicodedata
from collections.abc import Sequence

from app.checks import SupplierFacts
from app.checks.common import as_cnpj, read
from app.reading import Reading
from app.statuses import DocumentType, Reason


def as_name(text: str) -> str | None:
    """A name without case, accents and repeated spaces."""
    decomposed = unicodedata.normalize("NFKD", text)
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(plain.casefold().split()) or None


def supplier_of_case(
    reading: Reading,
    type: DocumentType,
    suppliers: Sequence[SupplierFacts],
    buyer_cnpj: str,
) -> SupplierFacts | None:
    """The one of the ERP suppliers that the document identifies, active or not.

    By CNPJ; a delivery sheet that shows none, by name. Never the buyer.
    """
    cnpj, problem = read(reading, "supplier_cnpj", as_cnpj)
    matches: list[SupplierFacts] = []
    if cnpj is not None:
        matches = [s for s in suppliers if as_cnpj(s.cnpj) == cnpj]
    elif type == DocumentType.delivery_sheet and problem == Reason.data_missing:
        name, _ = read(reading, "supplier_name", as_name)
        matches = [s for s in suppliers if name and as_name(s.name) == name]
    if len(matches) != 1 or as_cnpj(matches[0].cnpj) == as_cnpj(buyer_cnpj):
        return None
    return matches[0]
