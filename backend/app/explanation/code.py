"""The explanation that code writes (docs/EXPLANATION.md)."""

import logging
from collections import Counter
from collections.abc import Callable
from decimal import Decimal

from app.explanation.guard import refusals
from app.schemas.cases import CaseCheck, CaseFinding, Explanation
from app.statuses import CheckOutcome, Reason

logger = logging.getLogger(__name__)


def _number(value: str | int) -> str:
    """The Brazilian form, with the decimal places that the finding has."""
    return f"{Decimal(value):,f}".translate(str.maketrans(",.", ".,"))


def _money(value: str | int) -> str:
    sign = "-" if Decimal(value) < 0 else ""
    return f"{sign}R$ {_number(value).removeprefix('-')}"


def _amount(value: str | int) -> str:
    """Nothing for a zero: the guard refuses "R$ 0,00"."""
    return f", de {_money(value)}" if Decimal(value) else ""


def _differs(subject: str, finding: CaseFinding, key: str) -> str:
    told = _amount(finding.found[key])
    told += "," if told else ""
    calculated = _amount(finding.expected[key])
    return f"{subject}{told} difere do total calculado{calculated}"


def _negative_value(finding: CaseFinding) -> str:
    (value,) = finding.found.values()
    return f"a nota tem um valor negativo, de {_money(value)}"


def _total_not_above_zero(finding: CaseFinding) -> str:
    total = finding.found["total"]
    if not Decimal(total):
        return "o total da nota é nulo"
    return f"o total da nota é negativo, de {_money(total)}"


def _charged(finding: CaseFinding) -> str:
    charged = f"a soma cobrada no pedido é de R$ {_number(finding.found['charged'])}"
    # An order of zero has no maximum to say: the guard refuses "R$ 0,00"
    if not Decimal(finding.expected["order_total"]):
        return f"{charged}, acima do total do pedido"
    return f"{charged}, acima do máximo de R$ {_number(finding.expected['maximum'])}"


def _from_the_order(finding: CaseFinding) -> str:
    """Said only when K6 is the only reason."""
    order_total = finding.expected["order_total"]
    if not Decimal(order_total):
        return ""
    # A percent that rounds to 0,00% says nothing, and the guard refuses it
    percent = finding.difference["percent"]
    shown = f" ({_number(percent)}%)" if Decimal(percent) else ""
    return (
        f". A diferença para o total do pedido, de R$ {_number(order_total)}, "
        f"é de R$ {_number(finding.difference['amount'])}{shown}"
    )


_ORDER = "o pedido citado no documento"
# Names no case, number, status or date: every reader of a case gets the same text
_DUPLICATE = "outro documento parece ser o mesmo"

# The reasons that have a sentence, each with its clause
_SENTENCES: dict[Reason, Callable[[CaseFinding], str]] = {
    Reason.not_registered: lambda _: (
        "o fornecedor do documento está sem cadastro no ERP"
    ),
    Reason.inactive_supplier: lambda _: "o fornecedor do documento está inativo",
    Reason.buyers_own_cnpj: lambda _: (
        "o fornecedor do documento tem o CNPJ da própria empresa"
    ),
    Reason.other_recipient: lambda _: (
        "o CNPJ do destinatário difere do CNPJ da empresa"
    ),
    Reason.order_not_found: lambda _: f"{_ORDER} é inexistente no ERP",
    Reason.order_closed: lambda _: f"{_ORDER} está encerrado",
    Reason.order_cancelled: lambda _: f"{_ORDER} está cancelado",
    Reason.other_supplier: lambda _: f"{_ORDER} é de outro fornecedor",
    Reason.more_than_one_order: lambda _: "o documento cita vários pedidos",
    Reason.line_total_differs: lambda f: _differs(
        f"na linha {f.expected['line']}, o total informado", f, "line_total"
    ),
    Reason.total_differs: lambda f: _differs("o total informado na nota", f, "total"),
    Reason.negative_value: _negative_value,
    Reason.total_not_above_zero: _total_not_above_zero,
    Reason.total_above_tolerance: _charged,
    Reason.same_file: lambda _: _DUPLICATE,
    Reason.same_number: lambda _: _DUPLICATE,
}

# Said with no figure and no count when more than one finding has the reason
_SEVERAL = {
    Reason.line_total_differs: (
        "em várias linhas, o total informado difere do total calculado"
    ),
    Reason.negative_value: "a nota tem vários valores negativos",
}


def _clause(finding: CaseFinding, repeated: bool) -> str:
    assert finding.reason  # by_code gives no finding without one
    if repeated and finding.reason in _SEVERAL:
        return _SEVERAL[finding.reason]
    return _SENTENCES[finding.reason](finding)


def _sections(findings: list[CaseFinding]) -> str:
    *first, last = sorted({f.passage.section for f in findings})
    return f"seções {', '.join(first)} e {last}" if first else f"seção {last}"


def _by_policy(findings: list[CaseFinding]) -> list[tuple[str, str, str]]:
    """Each policy with its sections and its facts."""
    reasons = Counter(f.reason for f in findings)
    policies: dict[str, list[CaseFinding]] = {}
    for finding in findings:
        policies.setdefault(finding.passage.policy_code, []).append(finding)
    return [
        (
            policy,
            _sections(own),
            # a clause is written once
            "; ".join(dict.fromkeys(_clause(f, reasons[f.reason] > 1) for f in own)),
        )
        for policy, own in policies.items()
    ]


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _rule(policy: str, sections: str) -> str:
    return f"Vale a {policy}, {sections}: uma pessoa precisa decidir."


def _in_one_sentence(told: list[tuple[str, str, str]]) -> str:
    facts = "; ".join(f"pela {code}, {where}, {what}" for code, where, what in told)
    return f"{_capital(facts)}."


def _text(findings: list[CaseFinding]) -> str:
    """K6 compares, so its clause is a sentence alone, followed by its rule."""
    above = [f for f in findings if f.reason == Reason.total_above_tolerance]
    told = _by_policy([f for f in findings if f not in above])
    if above:
        charged = _capital(_clause(above[0], False))
        rule = _rule(above[0].passage.policy_code, _sections(above))
        if not told:
            return f"{charged}{_from_the_order(above[0])}. {rule}"
        return f"{_in_one_sentence(told)} {charged}. {rule}"
    if len(told) > 3:  # a sentence for each would give five: the limit is four
        return f"{_in_one_sentence(told)} Uma pessoa precisa decidir."
    if len(told) != 1:
        several = [f"Pela {code}, {where}, {what}." for code, where, what in told]
        return " ".join([*several, "Uma pessoa precisa decidir."])
    ((policy, sections, what),) = told
    return f"{_capital(what)}. {_rule(policy, sections)}"


def _not_passed(checks: list[CaseCheck]) -> list[CaseFinding]:
    return [
        finding
        for check in checks
        if check.result != CheckOutcome.pass_
        for finding in check.findings
    ]


def facts(checks: list[CaseCheck]) -> list[str]:
    """What the text of code says, one finished sentence a line, a fact of a policy
    with that policy and its sections in brackets, for a case that has a text. It
    is all that the model is told: no text of the document can be in it.
    """
    findings = _not_passed(checks)
    told = [
        f"{_capital(fact)}. [{policy}, {sections}]"
        for policy, sections, what in _by_policy(findings)
        for fact in what.split("; ")
    ]
    if all(f.reason == Reason.total_above_tolerance for f in findings):
        if difference := _from_the_order(findings[0]).removeprefix(". "):
            told.append(f"{difference}.")
    return told


def by_code(checks: list[CaseCheck]) -> Explanation:
    """Every finding of a check that is not a pass must have a sentence."""
    findings = _not_passed(checks)
    return Explanation(
        text=_text([f for f in findings if f.reason]),
        source="code",
        passages=list({f.passage.id: f.passage for f in findings}.values()),
    )


def explain(checks: list[CaseCheck]) -> Explanation | None:
    """Why the case needs a person, or None: never a part of it."""
    findings = _not_passed(checks)
    if not findings or any(f.reason not in _SENTENCES for f in findings):
        return None
    explanation = by_code(checks)
    if broken := refusals(explanation.text, checks, explanation.passages):
        logger.warning("The guard refuses the text of code: %s", ", ".join(broken))
        return None
    return explanation
