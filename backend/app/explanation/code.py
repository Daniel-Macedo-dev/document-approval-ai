"""The explanation that code writes (docs/EXPLANATION.md)."""

import logging
from collections import Counter
from collections.abc import Callable
from datetime import date
from decimal import Decimal

from app.explanation.guard import refusals
from app.schemas.cases import CaseCheck, CaseFinding, Explanation
from app.statuses import CheckOutcome, Reason, Rule

logger = logging.getLogger(__name__)
# Each finding with the check that has it
_Findings = list[tuple[CaseCheck, CaseFinding]]


def _number(value: str | int) -> str:
    """The Brazilian form, with the decimal places that the finding has."""
    return f"{Decimal(value):,f}".translate(str.maketrans(",.", ".,"))


def _money(value: str | int) -> str:
    sign = "-" if Decimal(value) < 0 else ""
    return f"{sign}R$ {_number(value).removeprefix('-')}"


def _amount(value: str | int) -> str:
    """Nothing for a zero: the guard refuses "R$ 0,00"."""
    return f", de {_money(value)}" if Decimal(value) else ""


def _differs(
    subject: str, finding: CaseFinding, key: str, other: str = "total calculado"
) -> str:
    told = _amount(finding.found[key])
    told += "," if told else ""
    return f"{subject}{told} difere do {other}{_amount(finding.expected[key])}"


def _units(value: str | int) -> str:
    return f"{_number(value)} {'unidade' if Decimal(value) == 1 else 'unidades'}"


def _day(value: str | int) -> str:
    return f"{date.fromisoformat(str(value)):%d/%m/%Y}"


def _negative_value(finding: CaseFinding, *_: object) -> str:
    (value,) = finding.found.values()
    return f"a nota tem um valor negativo, de {_money(value)}"


def _total_not_above_zero(finding: CaseFinding, *_: object) -> str:
    total = finding.found["total"]
    if not Decimal(total):
        return "o total da nota é nulo"
    return f"o total da nota é negativo, de {_money(total)}"


def _charged(finding: CaseFinding, *_: object) -> str:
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


# With one of these in K4, a quantity is not in its sum: it was not read, here or
# in another case, or it is below zero and adds nothing
_LEFT_OUT = (Reason.data_missing, Reason.data_unclear, Reason.quantity_not_above_zero)


def _above_allowed(finding: CaseFinding, check: CaseCheck, unread: bool = False) -> str:
    """With `unread`, not every line of the document was read."""
    partial = unread or any(f.reason in _LEFT_OUT for f in check.findings)
    total = "" if partial else f", de {_units(finding.found['sum'])},"
    limit = _units(finding.expected["up_to"])
    return f"a soma das quantidades de um item{total} difere do limite, de {limit}"


# What each check could not check
_CHECKED = {
    Rule.K1: "o fornecedor",
    Rule.K2: "o pedido",
    Rule.K4: "a quantidade",
    Rule.K5: "o preço",
    Rule.K6: "o total no pedido",
    Rule.K7: "a duplicidade",
    Rule.K8: "o vencimento",
}


def _not_checked(why: str) -> Callable[[CaseFinding, CaseCheck], str]:
    def clause(finding: CaseFinding, check: CaseCheck) -> str:
        # K8 cites POL-03 where it needs the contract of an amendment
        amended = check.rule == Rule.K8 and finding.passage.policy_code == "POL-03"
        what = "o contrato" if amended else _CHECKED[check.rule]
        return f"{why}, não foi possível conferir {what}"

    return clause


def _fixed(clause: str) -> Callable[..., str]:
    return lambda *_: clause


_ORDER = "o pedido citado no documento"
# Names no case, number, status or date: every reader of a case gets the same text
_DUPLICATE = "outro documento parece ser o mesmo"
_MISSING = {
    "check": "a conferência não foi feita",  # the case was given up
    "counted cases": "falta o total de outra nota do pedido",
}

# The reasons that have a sentence, each with its clause
_SENTENCES: dict[Reason, Callable[[CaseFinding, CaseCheck], str]] = {
    Reason.not_registered: _fixed("o fornecedor do documento está sem cadastro no ERP"),
    Reason.inactive_supplier: _fixed("o fornecedor do documento está inativo"),
    Reason.buyers_own_cnpj: _fixed(
        "o fornecedor do documento tem o CNPJ da própria empresa"
    ),
    Reason.other_recipient: _fixed("o CNPJ do destinatário difere do CNPJ da empresa"),
    Reason.order_not_found: _fixed(f"{_ORDER} é inexistente no ERP"),
    Reason.order_closed: _fixed(f"{_ORDER} está encerrado"),
    Reason.order_cancelled: _fixed(f"{_ORDER} está cancelado"),
    Reason.other_supplier: _fixed(f"{_ORDER} é de outro fornecedor"),
    Reason.more_than_one_order: _fixed("o documento cita vários pedidos"),
    Reason.line_total_differs: lambda f, _: _differs(
        f"na linha {f.expected['line']}, o total informado", f, "line_total"
    ),
    Reason.total_differs: lambda f, _: _differs(
        "o total informado na nota", f, "total"
    ),
    Reason.negative_value: _negative_value,
    Reason.total_not_above_zero: _total_not_above_zero,
    Reason.quantity_above_allowed: _above_allowed,
    Reason.item_not_on_order: _fixed("o pedido não tem um item do documento"),
    Reason.quantity_not_above_zero: lambda f, _: (
        f"na linha {f.found['line']}, a quantidade é nula ou negativa"
    ),
    Reason.price_above_contract: lambda f, _: _differs(
        "o preço unitário", f, "unit_price", "preço do contrato"
    ),
    Reason.contract_not_valid_on_date: lambda f, _: (
        f"a data da nota, {_day(f.found['issue_date'])}, "
        "está fora da vigência do contrato"
    ),
    Reason.total_above_tolerance: _charged,
    Reason.same_file: _fixed(_DUPLICATE),
    Reason.same_number: _fixed(_DUPLICATE),
    Reason.due_too_early: lambda f, _: (
        f"o vencimento da nota, {_day(f.found['due_date'])}, "
        f"difere do vencimento do contrato, {_day(f.expected['due_date'])}"
    ),
    Reason.end_before_start: _fixed(
        "as datas de início e fim da vigência estão invertidas"
    ),
    Reason.price_not_above_zero: _fixed("há um preço unitário nulo ou negativo"),
    Reason.negative_term: _fixed("o prazo de pagamento é negativo"),
    Reason.data_missing: lambda f, _: _MISSING.get(
        str(f.found.get("missing")), "falta um dado para a conferência"
    ),
    Reason.data_unclear: lambda f, _: (
        "há um dado incerto em outro documento do pedido"
        if f.found.get("missing") == "counted cases"
        else "há um dado incerto"
    ),
    Reason.erp_unavailable: _not_checked("sem resposta do ERP"),
    Reason.model_error: _fixed("a leitura do documento falhou"),
    Reason.order_not_valid: _not_checked("sem um pedido válido"),
    Reason.no_supplier: _not_checked("sem fornecedor identificado"),
    Reason.no_delivery_record: _fixed("não há registro de entrega de um item"),
    Reason.no_contract_price: _fixed("não há preço de contrato para um item"),
    Reason.contracts_disagree: _fixed("há contratos com dados que diferem"),
    Reason.more_than_one_due_date: _fixed("o documento cita vários vencimentos"),
    Reason.pages_not_read: _fixed("há páginas que não foram lidas"),
    Reason.too_many_items: _fixed(
        "o documento tem itens demais para a leitura completa"
    ),
    Reason.no_approved_contract: _fixed("falta o contrato que o aditivo cita"),
}

# Said with no figure and no count when more than one finding has the reason
_SEVERAL = {
    Reason.line_total_differs: (
        "em várias linhas, o total informado difere do total calculado"
    ),
    Reason.negative_value: "a nota tem vários valores negativos",
    Reason.quantity_above_allowed: (
        "em vários itens, a soma das quantidades difere do limite"
    ),
    Reason.quantity_not_above_zero: (
        "em várias linhas, a quantidade é nula ou negativa"
    ),
    Reason.price_above_contract: (
        "em várias linhas, o preço unitário difere do preço do contrato"
    ),
    Reason.contract_not_valid_on_date: (
        "a data da nota está fora da vigência do contrato"
    ),
}


def _clause(
    check: CaseCheck, finding: CaseFinding, reasons: Counter[Reason | None]
) -> str:
    """`reasons` counts those of all the checks."""
    assert finding.reason  # by_code gives no finding without one
    if reasons[finding.reason] > 1 and finding.reason in _SEVERAL:
        return _SEVERAL[finding.reason]
    # K8 says that lines may be missing, and K4 cannot tell
    if finding.reason == Reason.quantity_above_allowed:
        unread = reasons[Reason.pages_not_read] or reasons[Reason.too_many_items]
        return _above_allowed(finding, check, bool(unread))
    return _SENTENCES[finding.reason](finding, check)


def _sections(findings: list[CaseFinding]) -> str:
    *first, last = sorted({f.passage.section for f in findings})
    return f"seções {', '.join(first)} e {last}" if first else f"seção {last}"


def _by_policy(findings: _Findings) -> list[tuple[str, str, str]]:
    """Each policy with its sections and its facts."""
    reasons = Counter(f.reason for _, f in findings)
    policies: dict[str, _Findings] = {}
    for check, finding in findings:
        policies.setdefault(finding.passage.policy_code, []).append((check, finding))
    return [
        (
            policy,
            _sections([f for _, f in own]),
            # a clause is written once
            "; ".join(dict.fromkeys(_clause(c, f, reasons) for c, f in own)),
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


def _text(findings: _Findings, partial: bool) -> str:
    """K6 compares, so its clause is a sentence alone, followed by its rule."""
    above = [p for p in findings if p[1].reason == Reason.total_above_tolerance]
    told = _by_policy([p for p in findings if p not in above])
    if above:
        check, finding = above[0]
        charged = _capital(_clause(check, finding, Counter()))
        difference = _from_the_order(finding)
        if partial:  # an invoice is left out: the sum is at least this much
            charged = charged.replace(" é de ", " é de no mínimo ")
            difference = ""
        rule = _rule(finding.passage.policy_code, _sections([f for _, f in above]))
        if not told:
            return f"{charged}{difference}. {rule}"
        return f"{_in_one_sentence(told)} {charged}. {rule}"
    if len(told) > 3:  # a sentence for each would give five: the limit is four
        return f"{_in_one_sentence(told)} Uma pessoa precisa decidir."
    if len(told) != 1:
        several = [f"Pela {code}, {where}, {what}." for code, where, what in told]
        return " ".join([*several, "Uma pessoa precisa decidir."])
    ((policy, sections, what),) = told
    return f"{_capital(what)}. {_rule(policy, sections)}"


def _not_passed(checks: list[CaseCheck]) -> _Findings:
    return [
        (check, finding)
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
    if all(f.reason == Reason.total_above_tolerance for _, f in findings):
        if difference := _from_the_order(findings[0][1]).removeprefix(". "):
            told.append(f"{difference}.")
    return told


def by_code(checks: list[CaseCheck], partial: bool = False) -> Explanation:
    """Every finding of a check that is not a pass must have a sentence. With
    `partial`, the charged sum of K6 leaves out an invoice of the order.
    """
    findings = _not_passed(checks)
    return Explanation(
        text=_text([p for p in findings if p[1].reason], partial),
        source="code",
        passages=list({f.passage.id: f.passage for _, f in findings}.values()),
    )


def explain(checks: list[CaseCheck], partial: bool = False) -> Explanation | None:
    """Why the case needs a person, or None: never a part of it."""
    findings = _not_passed(checks)
    if not findings or any(f.reason not in _SENTENCES for _, f in findings):
        return None
    explanation = by_code(checks, partial)
    if broken := refusals(explanation.text, checks, explanation.passages):
        logger.warning("The guard refuses the text of code: %s", ", ".join(broken))
        return None
    return explanation
