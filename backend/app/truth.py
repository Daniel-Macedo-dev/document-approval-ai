"""The truth file: one JSON per document with what a correct reading gives.

Values: dates YYYY-MM-DD, money and quantities as text with a point and no
thousands mark, CNPJ digits only, the rest as printed. A field that the page
does not show is absent.
"""

import re
from typing import Annotated, Literal, NamedTuple, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.statuses import CHECKS, CheckOutcome, DocumentType, Rule


class FieldNames(NamedTuple):
    header: tuple[str, ...]
    lines: tuple[str, ...]  # each is lines.<n>.<name>, with n from 1


_PARTIES = ("number", "supplier_name", "supplier_cnpj", "recipient_cnpj")
_CONTRACT = FieldNames(
    (*_PARTIES, "valid_from", "valid_until", "payment_term_days"),
    ("item", "description", "unit_price", "clause"),
)

# The names of the extracted fields, for the truth files, the reader and the screens
FIELD_NAMES: dict[DocumentType, FieldNames] = {
    DocumentType.invoice: FieldNames(
        (
            *_PARTIES,
            "issue_date",
            "due_date",
            "order_number",
            "freight",
            "other_charges",
            "taxes",
            "discount",
            "total",
        ),
        ("item", "description", "quantity", "unit_price", "line_total"),
    ),
    DocumentType.contract: _CONTRACT,
    DocumentType.amendment: _CONTRACT._replace(
        header=(*_CONTRACT.header, "amendment_number")
    ),
    DocumentType.delivery_sheet: FieldNames(
        (*_PARTIES, "order_number", "delivered_on"),
        ("item", "description", "quantity"),
    ),
}
# A second, different one on the page is <name>.2
SECOND_VALUES = ("order_number", "due_date")

ColumnLetter = Annotated[str, Field(pattern=r"^[A-Z]+$")]


class SheetColumns(BaseModel):
    """Where the lines of a sheet are."""

    model_config = ConfigDict(extra="forbid")

    item: ColumnLetter | None
    description: ColumnLetter | None
    quantity: ColumnLetter | None
    header_rows: list[Annotated[int, Field(ge=1)]] = Field(min_length=1)

    @model_validator(mode="after")
    def _names_a_column(self) -> Self:
        if not (self.item or self.description or self.quantity):
            raise ValueError("at least one of item, description and quantity")
        return self


class TruthField(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: str
    page: int = Field(ge=1)
    original_text: str
    cell: str | None = Field(default=None, pattern=r"^[A-Z]+[1-9][0-9]*$")


def _is_field_name(name: str, document_type: DocumentType) -> bool:
    header, lines = FIELD_NAMES[document_type]
    if line := re.fullmatch(r"lines\.[1-9][0-9]*\.(\w+)", name):
        return line[1] in lines
    first = name.removesuffix(".2")
    return name in header or (first in SECOND_VALUES and first in header)


class TruthFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: DocumentType
    fields: dict[str, TruthField]
    columns: SheetColumns | None = None
    planted_faults: list[str]
    expected_checks: dict[Rule, CheckOutcome]
    expected_route: Literal["waiting_approval", "waiting_review"]

    @model_validator(mode="after")
    def _names_and_positions_fit_the_type(self) -> Self:
        for name in self.fields:
            if not _is_field_name(name, self.type):
                raise ValueError(f"{name} is not a field of {self.type}")
        positions = [self.columns, *(field.cell for field in self.fields.values())]
        if self.type != DocumentType.delivery_sheet and any(positions):
            raise ValueError("only a delivery_sheet has cells and columns")
        return self

    @model_validator(mode="after")
    def _checks_and_route_agree(self) -> Self:
        if set(self.expected_checks) != set(CHECKS[self.type]):
            raise ValueError(f"expected_checks must have the checks of {self.type}")
        consistent = set(self.expected_checks.values()) == {CheckOutcome.pass_}
        if consistent != (self.expected_route == "waiting_approval"):
            raise ValueError("only a pass on every check goes to waiting_approval")
        return self
