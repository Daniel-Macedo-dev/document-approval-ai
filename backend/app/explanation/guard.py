"""The guard of an explanation. What it cannot prove, it refuses."""

import re
from collections.abc import Iterable, Iterator
from decimal import Decimal
from enum import StrEnum, auto

from app.checks.common import as_cnpj, as_date
from app.explanation.claims import CNPJ, Claim, Kind, as_code, claims, proofs
from app.explanation.forms import read, unmarked
from app.explanation.statements import statements, unlisted, without_clauses
from app.explanation.vocabulary import COMPARES, SHAPES, Shape
from app.explanation.words import normalise
from app.schemas.cases import CaseCheck, CaseFinding, Passage
from app.statuses import CheckOutcome, Reason

_UUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.IGNORECASE)
_LONGEST = 2000  # characters
# The last part of the key of a value that is money
_MONEY = frozenset(
    "unit_price line_total total amount order_total maximum charged "
    "freight other_charges taxes discount".split()
)
# The value of a finding of K3 that says which side is the larger
_COMPUTED = {Reason.line_total_differs: "line_total", Reason.total_differs: "total"}
# Expected values that nothing is compared with
_NOT_COMPARED = frozenset({"page", "pages", "line", "already_counted"})


class Refusal(StrEnum):
    """The rules a text may break, in the order they are given."""

    empty_text = auto()
    too_long = auto()
    foreign_number = auto()
    foreign_date = auto()
    foreign_code = auto()
    false_citation = auto()
    false_quote = auto()
    approval_statement = auto()
    payment_statement = auto()
    link_or_code = auto()
    not_portuguese = auto()
    too_many_sentences = auto()
    false_comparison = auto()


_FOREIGN = {Kind.date: Refusal.foreign_date, Kind.code: Refusal.foreign_code}


def refusals(text: str, checks: list[CaseCheck], passages: list[Passage]) -> list[str]:
    """The rules that the text breaks. An empty list means it is proved."""
    if len(text) > _LONGEST:  # before anything is read
        return [Refusal.too_long]
    text = unmarked(text)
    shown, bad_mark = read(text)
    broken = set(_foreign_values(shown, checks, passages))
    if bad_mark:
        broken.add(Refusal.foreign_number)
    findings = [finding for check in checks for finding in check.findings]
    cited = [*passages, *(finding.passage for finding in findings)]
    clauses = {
        (as_code(f.contract.number), f.contract.clause)
        for f in findings
        if f.contract and f.contract.clause is not None
    }
    broken |= {Refusal(code) for code in statements(text, cited, clauses)}
    if not normalise(text):
        broken.add(Refusal.empty_text)
    if not broken and unlisted(text, cited):
        broken.add(Refusal.approval_statement)
    elif not broken and any(
        _false_comparison(left, checks) for left in without_clauses(text, cited)
    ):
        broken.add(Refusal.false_comparison)
    return [refusal for refusal in Refusal if refusal in broken]


def _foreign_values(
    text: str, checks: list[CaseCheck], passages: list[Passage]
) -> Iterator[Refusal]:
    known = _known(_held(checks))
    # A passage given apart may be named by its policy code. It gives no other value
    known |= {(Kind.code, as_code(p.policy_code)) for p in passages}
    for kind, value, written in claims(text):
        if (kind, value) not in known and (Kind.reference, written) not in known:
            yield _FOREIGN.get(kind, Refusal.foreign_number)


def _known(held: Iterable[Claim]) -> set[tuple[Kind, object]]:
    known = {(kind, value) for kind, value, _ in held if value is not None}
    # Money and percent numbers are numbers too
    return known | {
        (Kind.number, v) for k, v in known if k in (Kind.money, Kind.percent)
    }


def _false_comparison(sentence: str, checks: list[CaseCheck]) -> bool:
    """Whether a sentence compares and no finding of a failed check says so."""
    said = " ".join(sentence.split()).rstrip(" .!")
    return bool(COMPARES.search(said)) and not any(
        _says(finding, shape, match)
        for check in checks
        if check.result == CheckOutcome.fail
        for finding in check.findings
        for shape in SHAPES
        if shape.reason == finding.reason
        if (match := shape.pattern.fullmatch(said))
    )


def _says(finding: CaseFinding, shape: Shape, match: re.Match[str]) -> bool:
    """Whether the finding compares as the sentence does, each value on its side."""
    if key := _COMPUTED.get(shape.reason):
        found, expected = Decimal(finding.found[key]), Decimal(finding.expected[key])
        if not (found < expected if shape.down else found > expected):
            return False
    # What was delivered may set the limit, below what was ordered
    elif shape.reason == Reason.quantity_above_allowed and "pedido" in match["after"]:
        if Decimal(finding.found["sum"]) <= Decimal(finding.expected["ordered"]):
            return False
    invoice = [c for k, v in finding.found.items() for c in _stated(k, v)]
    difference = list(_difference(finding))
    other = [
        claim
        for k, v in finding.expected.items()
        if k not in _NOT_COMPARED
        for claim in _stated(k, v)
    ]
    sides = {"before": invoice, "amount": difference, "after": other}
    return all(
        (kind, value) in _known(held)
        for part, held in sides.items()
        for kind, value, _ in claims(match[part])
    )


def _held(checks: list[CaseCheck]) -> Iterator[Claim]:
    for check in checks:
        yield Claim(Kind.code, as_code(check.rule))
        for finding in check.findings:
            for key, value in [*finding.expected.items(), *finding.found.items()]:
                yield from _stated(key, value)
            yield from _difference(finding)
            yield from _cited(finding)


def _difference(finding: CaseFinding) -> Iterator[Claim]:
    for key, value in finding.difference.items():
        for claim in _stated(key, value):
            yield claim
            if isinstance(claim.value, Decimal):  # "-10.00" may be said as 10
                yield claim._replace(value=claim.value.copy_abs())


def _cited(finding: CaseFinding) -> Iterator[Claim]:
    passage, contract = finding.passage, finding.contract
    yield Claim(Kind.code, as_code(passage.policy_code))
    yield from proofs(passage.text)
    references = passage.section
    if contract:
        references += f" {contract.clause}"
        yield Claim(Kind.code, as_code(contract.number))
        digits = int(contract.number) if contract.number.isdecimal() else None
        for number in (contract.page, contract.amendment_number, digits):
            if number is not None:
                yield Claim(Kind.number, Decimal(number))
    for reference in re.findall(r"[0-9]+(?:\.[0-9]+)+", references):
        yield Claim(Kind.reference, reference)


def _stated(key: str, value: str | int) -> Iterator[Claim]:
    """What one expected, found or difference value of a finding holds."""
    name = key.rpartition(".")[2]  # the key gives the kind, never the decimals
    if name == "clause":  # only a reference, which _cited gives
        return
    kind = Kind.money if name in _MONEY else Kind.number
    kind = Kind.percent if name == "percent" else kind
    if isinstance(value, int):
        yield Claim(kind, Decimal(value))
    elif re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(T.*)?", value):
        yield Claim(Kind.date, as_date(value[:10]))
    elif CNPJ.fullmatch(value):
        yield Claim(Kind.code, as_cnpj(value))
    elif re.fullmatch(r"-?[0-9]+(\.[0-9]+)?", value):
        yield Claim(kind, Decimal(value))
    elif not _UUID.fullmatch(value):
        yield from proofs(value)
