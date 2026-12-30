"""The guard of an explanation: a comparison goes the way of a finding."""

import pytest

from app.explanation import Refusal, refusals
from app.schemas.cases import CaseCheck, CaseFinding
from app.statuses import CheckOutcome, Reason, Rule
from tests.explanation.test_guard import CHECKS, PRICE

FALSE = [Refusal.false_comparison]


def _check(
    rule: Rule,
    reason: Reason,
    expected: dict[str, str | int],
    found: dict[str, str | int],
    difference: dict[str, str | int],
    result: CheckOutcome = CheckOutcome.fail,
) -> list[CaseCheck]:
    finding = CaseFinding(
        reason=reason,
        expected=expected,
        found=found,
        difference=difference,
        fields=[],
        passage=PRICE,
        contract=None,
    )
    return [CaseCheck(rule=rule, result=result, findings=[finding])]


def _quantity(ordered: str, up_to: str, total: str) -> list[CaseCheck]:
    return _check(
        Rule.K4,
        Reason.quantity_above_allowed,
        {"item": "P-204", "ordered": ordered, "already_counted": "0", "up_to": up_to},
        {"item": "P-204", "quantity": total, "sum": total},
        {"units": "10"},
    )


def _computed(reason: Reason, expected: str, found: str) -> list[CaseCheck]:
    key = "line_total" if reason == Reason.line_total_differs else "total"
    return _check(Rule.K3, reason, {key: expected}, {key: found}, {"amount": "10.00"})


def _over_the_order(
    order_total: str, maximum: str, charged: str, difference: dict[str, str | int]
) -> list[CaseCheck]:
    """A finding of K6 with the values that the text of code reads."""
    return _check(
        Rule.K6,
        Reason.total_above_tolerance,
        {"order_total": order_total, "maximum": maximum},
        {"charged": charged},
        difference,
    )


CASES = {
    "over": _over_the_order(
        "5900.00", "6018.00", "6195.00", {"amount": "295.00", "percent": "5.00"}
    ),
    "zero_order": _over_the_order("0.00", "0.00", "10.00", {"amount": "10.00"}),
    "case": CHECKS,  # price, total against the order and due date
    "quantity": _quantity("100", "100", "110"),
    "delivered": _quantity("100", "90", "95"),  # above the delivery, not the order
    "total_up": _computed(Reason.total_differs, "100.00", "110.00"),
    "total_down": _computed(Reason.total_differs, "100.00", "90.00"),
    "line_up": _computed(Reason.line_total_differs, "100.00", "110.00"),
    "line_down": _computed(Reason.line_total_differs, "100.00", "90.00"),
    "passed": _check(
        Rule.K5,
        Reason.price_above_contract,
        {"unit_price": "118.00"},
        {"unit_price": "123.90"},
        {},
        CheckOutcome.cannot_check,
    ),
    "no_comparison": _check(
        Rule.K2,
        Reason.item_not_on_order,
        {"item": "P-204", "ordered": "0"},
        {"item": "P-204"},
        {},
    ),
}


@pytest.mark.parametrize(
    ("case", "text"),
    [
        # Price: the reversed direction, swapped values, "the same as" and changes
        ("case", "O preço da nota é menor que o do contrato."),
        ("case", "O preço da nota é o do contrato."),
        ("case", "O preço contratado mudou."),
        ("case", "R$ 118,00 passa do contratado, R$ 123,90."),
        ("case", "O preço cobrado, R$ 118,00, passa do contratado, R$ 123,90."),
        ("case", "O preço está acima de R$ 123,90."),
        ("case", "O preço do contrato é maior que o da nota."),
        ("case", "O preço é maior que o da nota."),
        ("case", "O preço passa do contratado e o total está abaixo do máximo."),
        ("case", "O preço está acima do contrato, mas é menor que o pedido."),
        ("case", "A diferença é menor que a tolerância."),
        ("case", "A diferença está abaixo do limite."),
        ("case", "A diferença está sob a tolerância da POL-07."),
        ("case", "O preço está sob o limite do contrato."),
        ("case", "O preço cobrado está entre o limite."),
        # A difference is not the value of the subject, nor the other way round
        ("case", "O preço, R$ 5,90, passa do contratado."),
        ("case", "O preço, R$ 5,90, passa do contratado, R$ 118,00."),
        ("case", "O preço está R$ 123,90 acima do contrato."),
        ("case", "O total, R$ 295,00, passa do máximo."),
        ("case", "O total cobrado, R$ 295,00, passa do máximo de R$ 6.018,00."),
        ("quantity", "A quantidade, 10, passa do pedido."),
        ("total_up", "O total da nota, R$ 10,00, está acima da soma dos itens."),
        # Total against the order
        ("case", "O total da nota está abaixo do máximo."),
        ("case", "O total cobrado não muda."),
        ("case", "O total está até o limite."),
        ("case", "O total de R$ 6.018,00 passa do máximo de R$ 6.195,00."),
        ("case", "O total passa do contratado."),
        ("case", "A nota cobra o total do pedido."),
        (
            "over",
            "A soma cobrada no pedido é de R$ 6.018,00, acima do máximo de "
            "R$ 6.195,00.",
        ),
        (
            "over",
            "A soma cobrada no pedido é de R$ 6.195,00, abaixo do máximo de "
            "R$ 6.018,00.",
        ),
        (
            "over",
            "A soma cobrada no pedido é de R$ 295,00, acima do máximo de R$ 6.018,00.",
        ),
        # A partial sum is compared as a whole one is
        (
            "over",
            "A soma cobrada no pedido é de no mínimo R$ 6.195,00, abaixo do máximo de "
            "R$ 6.018,00.",
        ),
        (
            "over",
            "A soma cobrada no pedido é de no mínimo R$ 6.018,00, acima do máximo de "
            "R$ 6.195,00.",
        ),
        (
            "over",
            "A soma cobrada no pedido é de no mínimo R$ 295,00, acima do máximo de "
            "R$ 6.018,00.",
        ),
        # The other phrases for a waiting case compare nothing
        ("quantity", "A soma das quantidades passa do pedido."),
        ("quantity", "A soma das quantidades está acima do limite."),
        ("case", "A quantidade é nula ou negativa, abaixo do limite."),
        (
            "case",
            "A data da nota está fora da vigência do contrato, depois do permitido.",
        ),
        # Due date and term
        ("case", "A nota vence depois do permitido."),
        ("case", "O vencimento é depois do prazo."),
        ("case", "O vencimento, 17/12/2026, é antes do permitido, 16/12/2026."),
        ("case", "O vencimento correto é 16/12/2026."),
        ("case", "O vencimento correto é 1."),
        ("case", "O vencimento é menor que o do contrato."),
        ("case", "O prazo da nota é maior que o do contrato."),
        ("case", "A nota tem o prazo do contrato."),
        ("case", "A nota vence no prazo do contrato."),
        # "The same as", said with no word of comparison
        ("case", "O preço da nota e o contratado são um preço."),
        ("case", "O total da nota é a recebida."),
        *[
            ("case", f"{subject} {claim}.")
            for subject in ("O preço", "O total", "A quantidade", "O vencimento")
            for claim in (
                "é o do contrato",
                "é menor que o do contrato",
                "está abaixo de um limite",
            )
        ],
        # Quantity
        ("quantity", "A quantidade está abaixo do pedido."),
        ("quantity", "A quantidade é menor que o limite."),
        ("quantity", "A quantidade cobrada, 100, passa do pedido, 110."),
        ("quantity", "A quantidade é a do pedido."),
        ("delivered", "A quantidade passa do pedido."),
        # The computed totals
        ("total_up", "O total da nota está abaixo da soma dos itens."),
        ("total_down", "O total da nota está acima da soma dos itens."),
        ("total_up", "O total da nota passa do máximo."),
        ("total_up", "O total do item está acima."),
        ("total_up", "O total de R$ 100,00 está acima da soma de R$ 110,00."),
        ("line_up", "O total do item está abaixo."),
        ("line_down", "O total do item está acima."),
        ("line_up", "O total da nota está acima."),
        ("line_up", "O total do item está acima da soma dos itens."),
        # No finding of a check that failed, or a reason that compares nothing
        ("passed", "O preço passa do contratado."),
        ("no_comparison", "A quantidade passa do pedido."),
    ],
)
def test_a_false_comparison_is_refused(case: str, text: str) -> None:
    assert refusals(text, CASES[case], []) == FALSE


@pytest.mark.parametrize(
    "text",
    [  # refused already for a word that is not listed
        "O preço cobrado está entre os limites.",
        "O total cobrado é o maior aceito sem revisão.",
        "A nota vence no dia permitido.",
    ],
)
def test_a_comparison_with_an_unlisted_word_is_still_refused(text: str) -> None:
    assert refusals(text, CHECKS, []) == [Refusal.approval_statement]


@pytest.mark.parametrize(
    ("case", "text"),
    [
        (
            "over",
            "A soma cobrada no pedido é de R$ 6.195,00, acima do máximo de "
            "R$ 6.018,00.",
        ),
        (
            "zero_order",
            "A soma cobrada no pedido é de R$ 10,00, acima do total do pedido.",
        ),
        (
            "over",
            "A soma cobrada no pedido é de no mínimo R$ 6.195,00, acima do máximo de "
            "R$ 6.018,00.",
        ),
        (
            "zero_order",
            "A soma cobrada no pedido é de no mínimo R$ 10,00, acima do total do "
            "pedido.",
        ),
        ("case", "O preço cobrado, R$ 123,90, passa do contratado, R$ 118,00."),
        (
            "case",
            "O preço unitário de R$ 123,90 está R$ 5,90 acima dos R$ 118,00 do "
            "contrato.",
        ),
        ("case", "O total cobrado, R$ 6.195,00, passa do máximo de R$ 6.018,00."),
        ("case", "O total de R$6.195,00 passa do máximo de R$ 6.018,00."),
        ("case", "O vencimento, 16/12/2026, é 1 dia antes do permitido, 17/12/2026."),
        ("case", "A nota vence 1 dia antes do permitido."),
        ("case", "A nota cobra R$ 295,00 a mais que o pedido."),
        ("case", "O prazo de pagamento da nota é menor que o do contrato."),
        ("case", "O preço unitário do item P-204 está acima do contrato."),
        (
            "case",
            "A nota vence antes do prazo. Ela também cobra mais que o pedido. Por "
            "isso, uma pessoa precisa decidir.",
        ),
        ("case", "O preço passou do contratado, e uma pessoa precisa decidir."),
        (
            "case",
            "O preço cobrado passa do contratado, por isso uma pessoa precisa decidir.",
        ),
        ("case", "Se o preço for maior, uma pessoa precisa decidir."),
        ("case", "O preço está acima; a nota precisa de revisão por uma pessoa."),
        ("case", "O vencimento correto é 2026-12-17."),
        ("case", "O vencimento é 16/12/2026, mas o contrato pede 17/12/2026."),
        (
            "case",
            "Pela POL-03, nenhum centavo acima do preço contratado é aceito sem "
            "revisão.",
        ),
        ("quantity", "A quantidade cobrada, 110, passa do pedido, 100."),
        ("quantity", "A quantidade do item P-204 está acima do limite."),
        ("delivered", "A quantidade está acima do limite."),
        ("total_up", "O total da nota está acima da soma dos itens."),
        ("total_up", "O total da nota, R$ 110,00, está acima da soma, R$ 100,00."),
        ("total_down", "O total da nota é menor que a soma dos itens."),
        ("line_up", "O total do item está R$ 10,00 acima de R$ 100,00."),
        ("line_down", "O total do item está abaixo."),
    ],
)
def test_a_true_comparison_is_proved(case: str, text: str) -> None:
    assert refusals(text, CASES[case], []) == []
