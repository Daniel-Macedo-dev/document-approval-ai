from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated

from pydantic import PlainSerializer


def _two_decimals(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01"), ROUND_HALF_UP))


# Money leaves the API as text with two decimals
Money = Annotated[
    Decimal, PlainSerializer(_two_decimals, return_type=str, when_used="json")
]
