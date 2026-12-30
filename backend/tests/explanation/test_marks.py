"""The guard of an explanation: where a mark or a separator beside a number counts."""

import uuid

import pytest

from app.explanation import Refusal, refusals
from app.schemas.cases import FindingContract, Passage
from app.statuses import Rule
from tests.explanation.test_forms import CHECKS, PRICE, _check, _finding, judge

TOLERANCE = Passage(
    id=uuid.uuid4(),
    policy_code="POL-07",
    section="2.1",
    text="O total precisa de revisão.",
)

# Beside CHECKS: the clause 4.1, held only as a clause, a total and an amount of 1
MARKS = [
    *CHECKS,
    _check(
        Rule.K5,
        _finding(
            {"unit_price": "118.00", "clause": "4.1"},
            {"total": "6195.00"},
            {"amount": "1.00"},
            FindingContract(
                case_id=uuid.uuid4(),
                number="CT-031",
                amendment_number=0,
                clause="4.1",
                page=3,
            ),
        ),
    ),
    _check(Rule.K3, _finding({}, {}).model_copy(update={"passage": TOLERANCE})),
]
# Here 1 is a quantity and nothing else
ONE_UNIT = [_check(Rule.K4, _finding({}, {"quantity": "1"}))]


@pytest.mark.parametrize(
    "text",
    [
        "Total (R$): 50,00.",
        "O preço em R$ é 50,00.",
        "O preço é de 50,00 (R$).",
        "O preço (R$) é de 123,90.",
        "Total (%): 50.",
        "A diferença é de 50 %%.",
        "A diferença é de 5 % %.",
        "A diferença é de 5 %o.",
        "O total é de R$ P-204.",
        "O total é de R$ 17/11/2026.",
        "O preço é de R$ 50%.",  # refused before
        "A diferença é de 17/11/2026%.",
        "A diferença é de 5porcento.",
        "A diferença é de 5por cento.",
    ],
)
def test_a_currency_or_percent_mark_out_of_its_form_is_refused(text: str) -> None:
    assert Refusal.foreign_number in refusals(text, MARKS, [])


@pytest.mark.parametrize(
    "text",
    [
        "A diferença é de R$ ,10.",  # refused before
        "A diferença é de ,5%.",
        "A nota cobra .50 unidades.",
        "O preço é de R$ 123,90-.",
        "A quantidade é de 50- unidades.",
        "A diferença é de 5%-.",
    ],
)
def test_a_separator_or_minus_with_nothing_beside_it_is_refused(text: str) -> None:
    assert Refusal.foreign_number in refusals(text, MARKS, [])


@pytest.mark.parametrize(
    "text",
    [
        "O preço é de 118,00 reais e 50 por unidade.",
        "O preço é de 118,00 reais, com 50.",
        "O preço é de 1 real e 50.",
        "A nota cobra 50 mais 50 unidades.",
        "A nota cobra 50 por 50 unidades.",
        "A quantidade é de 50 ou 50.",
        "A quantidade é de 50 e mais 50 unidades.",
    ],
)
def test_an_amount_in_parts_is_refused(text: str) -> None:
    assert Refusal.foreign_number in refusals(text, MARKS, [])


@pytest.mark.parametrize(
    ("said", "amount"),
    [
        ("São 5 mil e 900 reais.", "900,00"),
        ("São 5 mil e 900 reais.", "5,00"),  # refused before
        ("São mil e 900 reais.", "900,00"),
        ("São 2 mil e 300 reais.", "300,00"),
        ("São 3 mil e 4 mil e 700 reais.", "700,00"),
        ("São 2 milhões e 500 reais.", "500,00"),
        ("São 5 reais e 90.", "5,00"),
        ("São 5 reais e 90.", "90,00"),
        ("São 5 reais e noventa centavos.", "5,00"),
        ("São 7 reais e noventa e cinco centavos.", "7,00"),
    ],
)
def test_a_number_in_parts_of_a_passage_proves_no_amount(
    said: str, amount: str
) -> None:
    passage = PRICE.model_copy(update={"text": said})
    finding = _finding({}, {}).model_copy(update={"passage": passage})
    check = _check(Rule.K4, finding)

    text = f"O valor é de R$ {amount}."

    assert Refusal.foreign_number in refusals(text, [check], [])


def test_a_whole_amount_after_a_scale_is_still_proved() -> None:
    passage = PRICE.model_copy(update={"text": "São 5 mil folhas e R$ 900,00."})
    finding = _finding({}, {}).model_copy(update={"passage": passage})
    check = _check(Rule.K4, finding)

    assert refusals("O valor é de R$ 900,00.", [check], []) == []


@pytest.mark.parametrize(
    "text",
    [
        "A quantidade é de 4.1 unidades.",
        "O preço é de 4.1 por unidade.",
        "O preço é de 4.1/unidade.",
        "O vencimento é de 4.1 dias.",
        "A nota tem 4.1 páginas.",
        "A nota cobra 4.1.",
        "O total foi de 4.1.",
    ],
)
def test_the_number_of_a_clause_is_no_quantity_and_no_price(text: str) -> None:
    assert Refusal.foreign_number in refusals(text, MARKS, [])


@pytest.mark.parametrize(
    "text",
    [
        "O preço é de R$ 123,90 por unidade.",
        "O preço é de R$ 123,90/unidade.",
        "A diferença é de 5,00 %.",
        "Total: R$ 6.195,00.",
        "O preço (R$ 123,90) é cobrado na nota.",
        "A cláusula 4.1 do contrato CT-031 fixa R$ 118,00.",
        "O valor é de 1 real.",
        "O valor é de 1,00 real.",
        "Ver a POL-07 - seção 2.1.",
        "Ver as seções 2.1 ou 3.1.",
    ],
)
def test_a_mark_in_an_accepted_form_is_proved(text: str) -> None:
    assert refusals(text, MARKS, []) == []


def test_a_mark_in_parentheses_leaves_only_the_comparison_to_judge() -> None:
    # No shape of a comparison has parentheses
    text = "O preço (R$ 123,90) passa do contrato."

    assert judge(text) == [Refusal.false_comparison]


def test_one_real_needs_an_amount_of_one() -> None:
    text = "O valor é de 1 real."

    assert refusals(text, ONE_UNIT, []) == [Refusal.foreign_number]


def test_real_is_said_of_no_other_number() -> None:
    text = "O valor é de 123,90 real."

    assert refusals(text, MARKS, []) == [Refusal.approval_statement]
