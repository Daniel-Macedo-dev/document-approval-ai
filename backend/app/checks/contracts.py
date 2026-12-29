"""The contracts in force for a supplier, an item and a date.

K5 and K8 read them here, and nothing else works them out.
"""

import uuid
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from app.checks import ContractTerm
from app.checks.common import as_number


@dataclass(frozen=True)
class Contract:
    number: str  # as the original writes it
    start: date
    end: date | None
    payment_term_days: int | None
    # The terms that price the item: id, price, clause and page. Empty when the
    # contract does not price it, several only if one source repeats the item,
    # then by page, clause and id.
    prices: list[ContractTerm]

    def valid_on(self, day: date) -> bool:
        return self.end is not None and self.start <= day <= self.end


def _shown_first(contract: Contract) -> tuple[date, int, str]:
    digits = "".join(c for c in contract.number if c.isdecimal())
    return contract.start, int(digits or 0), as_number(contract.number) or ""


def _place(row: ContractTerm) -> tuple[bool, int, bool, str, uuid.UUID]:
    """Where a term is written. One without a page or clause comes last."""
    return row.page is None, row.page or 0, row.clause is None, row.clause or "", row.id


def contracts_in_force(
    terms: Iterable[ContractTerm],
    supplier_cnpj: str,
    day: date,
    item: str | None = None,
) -> list[Contract]:
    """The supplier's approved contracts, with their values in force on a date.

    The one to show comes first: the latest start, then the higher number,
    then the number as text. A contract is listed also when it is not valid on
    the date.
    """
    by_number: defaultdict[str | None, list[ContractTerm]] = defaultdict(list)
    for term in terms:
        if term.supplier_cnpj == supplier_cnpj:
            by_number[as_number(term.contract_number)].append(term)

    contracts = []
    for rows in by_number.values():
        originals = [row for row in rows if row.amendment_number == 0]
        if not originals:
            continue
        amendments = sorted(
            (row for row in rows if row.amendment_number > 0 and row.valid_from <= day),
            key=lambda row: (row.valid_from, row.amendment_number),
        )
        history = [*originals, *amendments]  # the last statement wins
        ends = [row.valid_until for row in history if row.valid_until is not None]
        days = [
            row.payment_term_days
            for row in history
            if row.payment_term_days is not None
        ]
        naming = [
            row
            for row in history
            if item is not None
            and row.item is not None
            and as_number(row.item) == as_number(item)
            and row.max_price is not None
        ]
        contracts.append(
            Contract(
                number=originals[0].contract_number,
                start=originals[0].valid_from,
                end=ends[-1] if ends else None,
                payment_term_days=days[-1] if days else None,
                prices=sorted(
                    (
                        row
                        for row in naming
                        if row.amendment_number == naming[-1].amendment_number
                    ),
                    key=_place,
                ),
            )
        )
    return sorted(contracts, key=_shown_first, reverse=True)
