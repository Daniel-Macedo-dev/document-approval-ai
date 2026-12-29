"""Writes a printed value the way the truth files do, or gives up."""

import re
import unicodedata
from datetime import date
from decimal import Decimal

# A Brazilian number: thousands with a point, decimals with a comma
_NUMBER = r"(-?) ?([1-9]\d{0,2}(?:\.\d{3})+|\d+)(,\d+)?"
_MONEY = re.compile(rf"(?:R\$ ?)?{_NUMBER}")
_QUANTITY = re.compile(rf"{_NUMBER}(?: ?[^\W\d_]+[23]?\.?)?")  # with its unit
_DATE = re.compile(r"(\d{2})/(\d{2})/(\d{4})")
_DATES = {"issue_date", "due_date", "valid_from", "valid_until", "delivered_on"}
# The most decimals each kind of number may have, from docs/RULES.md "Results"
_DECIMALS = dict.fromkeys(
    ("line_total", "freight", "other_charges", "taxes", "discount", "total"), 2
) | {"unit_price": 4, "quantity": 3}


def _number(found: re.Match[str], most: int, least: int) -> str | None:
    """With a point, and None when it has more than `most` significant decimals."""
    sign, whole, fraction = found.groups()
    decimals = (fraction or "")[1:].rstrip("0")
    # Money printed 1,250 reads as a thousands mark as much as one and a quarter
    ambiguous = most == 2 and "." not in whole and len(fraction or "") == len(",250")
    if len(decimals) > most or ambiguous:
        return None
    number = Decimal(f"{sign}{whole.replace('.', '')}.{decimals}")
    return f"{number:.{max(least, len(decimals))}f}"


def convert(name: str, printed: str) -> str | None:
    """The value of the field `name`, or None when it would take a guess."""
    kind = name.removesuffix(".2").rsplit(".", 1)[-1]
    text = unicodedata.normalize("NFKC", printed).strip()
    if kind.endswith("_cnpj"):
        digits = re.sub(r"\D", "", text)
        return digits if len(digits) == 14 else None
    if kind in _DATES:
        if not (found := _DATE.fullmatch(text)):
            return None
        day, month, year = map(int, found.groups())
        try:
            return date(year, month, day).isoformat()
        except ValueError:
            return None
    if (most := _DECIMALS.get(kind)) is None:
        return printed
    pattern, least = (_QUANTITY, 0) if kind == "quantity" else (_MONEY, 2)
    found = pattern.fullmatch(text)
    return _number(found, most, least) if found else None
