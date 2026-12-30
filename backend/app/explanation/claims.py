"""What a text states: every number, date and code in it."""

import re
from collections.abc import Iterator
from decimal import Decimal
from enum import StrEnum, auto
from typing import NamedTuple

from app.checks.common import as_cnpj, as_date
from app.explanation import words

CNPJ = re.compile(r"[0-9]{14}|[0-9]{2}\.[0-9]{3}\.[0-9]{3}/[0-9]{4}-[0-9]{2}")
_CHUNKS = re.compile(r"[\s()\[\]{}<>\"'“”‘’«»‹›„;!?=+—–―‒]+")
_MARKED = re.compile(r"(-?)(r\$)?[.,:]*(-?)%?(.*)")  # sign, "R$", sign and the rest
_NUMBER = re.compile(r"([0-9]{1,3}(\.[0-9]{3})+|[0-9]+)(,[0-9]+)?")
_DAY_FIRST = re.compile(r"([0-9]{1,2})([/.-])([0-9]{1,2})\2([0-9]{4})")
_DIGITS = r"[0-9]++(?:[.,][0-9]++)*+"
# After "reais e": digits, or number words before "centavos"
_CENTS = rf"(?: {_DIGITS}|(?: (?:e\b|{words.NUMBER_WORD.pattern}))++(?= centavos?\b))"
# A number written in parts, whose digits alone are not its value
_IN_PARTS = re.compile(
    rf"(?:(?<![\w.,/])(?<![a-z0-9]-){_DIGITS}|\b(?=mil(?: e)? [0-9]))"  # "mil e 9"
    r"(?: [0-9]{3}(?![0-9])(?:[.,][0-9]++)*+"  # "50 000"
    rf"| ?(?:mil|mi|bi|(?:m|b|tr)ilh(?:ao|oes))\b(?:(?: e)? {_DIGITS})?"  # "2 mil e 9"
    rf"| virgula(?: {_DIGITS})++| e mei[oa]\b"
    rf"| (?:reais|real) e{_CENTS}| ?centavos?\b)+"
)


class Kind(StrEnum):
    number = auto()
    money = auto()
    percent = auto()
    date = auto()
    code = auto()
    reference = auto()  # a section or a clause, "2.1"


class Claim(NamedTuple):
    kind: Kind
    value: object = None  # None: nothing can prove it
    written: str = ""  # a number with no sign or mark, which may be a reference


def as_code(text: str) -> str:
    """Letters and digits, upper case, without the leading zeros of each number."""
    code = ""
    for run in re.findall(r"[0-9]+|[^\W0-9_]+", words.normalise(text).upper()):
        if run.isdigit():  # the "-" keeps two numbers from merging into one
            run = "-" * code[-1:].isdigit() + (run.lstrip("0") or "0")
        code += run
    return code


def claims(text: str) -> Iterator[Claim]:
    plain = words.normalise(text)
    digits = words.to_digits(plain)
    spelled = words.NUMBER_WORD.search(words.FREE_WORDS.sub(" ", digits))
    if spelled or words.NEVER_PROVED.search(plain) or words.LEFT_OVER.search(digits):
        yield Claim(Kind.number)
    if words.LONE_DATE.search(digits):  # not part of a full date
        yield Claim(Kind.date)
    chunks = ["", *_CHUNKS.split(digits)]  # so every chunk has one before it
    for at, chunk in enumerate(chunks):
        if any(c.isnumeric() for c in chunk):
            yield _claim(chunks[at - 1].strip(".,:"), chunk, chunks[at + 1 : at + 3])


def proofs(text: str) -> Iterator[Claim]:
    """What a passage or a text value proves: nothing of a number in parts."""
    return claims(_IN_PARTS.sub(" _ ", words.normalise(text)))


def _claim(before: str, chunk: str, after: list[str]) -> Claim:
    """A chunk with a digit is exactly one kind of claim."""
    marked = _MARKED.fullmatch(chunk.strip(".,:"))
    assert marked  # every part of the pattern may be empty
    first, currency, second, rest = marked.groups()
    rest = rest.rstrip(".,:-")  # not in the pattern, where it would backtrack
    body = rest.removesuffix("%").rstrip(".,:-")
    after = [word.strip(".,:-") for word in after]
    money = bool(currency) or before in ("r$", "-r$") or after == ["de", "reais"]
    money = money or after[:1] in (["real"], ["reais"])
    percent = rest.endswith("%") or after[:1] == ["%"]
    sign = first or second or ("-" if before == "-r$" else "")
    if CNPJ.fullmatch(body):
        return Claim(Kind.code, as_cnpj(body))
    if match := _DAY_FIRST.fullmatch(body):
        body = f"{match[4]}-{int(match[3]):02}-{int(match[1]):02}"
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", body):
        return Claim(Kind.date, as_date(body))
    if any(c.isalpha() for c in body):
        return Claim(Kind.code, as_code(body))
    kind = Kind.percent if percent else Kind.money if money else Kind.number
    written = "" if sign or money or percent else body
    if _NUMBER.fullmatch(body) and not (money and percent):
        value = Decimal(sign + body.replace(".", "").replace(",", "."))
        return Claim(kind, value, written)
    if re.search(r"[0-9][/-][0-9]", body):
        return Claim(Kind.date)
    return Claim(kind, None, written)
