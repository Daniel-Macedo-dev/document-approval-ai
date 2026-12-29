"""The guard of an explanation: the only forms of a number, a date and a code."""

import uuid

import pytest

from app.explanation import Refusal, refusals
from app.schemas.cases import CaseCheck, CaseFinding, FindingContract, Passage
from app.statuses import CheckOutcome, Reason, Rule

NUMBER = Refusal.foreign_number
DATE = Refusal.foreign_date
CODE = Refusal.foreign_code

# No value of these findings is 1 or 2, so no such number is proved by chance
PRICE = Passage(
    id=uuid.uuid4(),
    policy_code="POL-03",
    section="3.1",
    text="O preço unitário acima do preço contratado precisa de revisão.",
)


def _finding(
    expected: dict[str, str | int],
    found: dict[str, str | int],
    difference: dict[str, str | int] | None = None,
    contract: FindingContract | None = None,
) -> CaseFinding:
    return CaseFinding(
        reason=Reason.price_above_contract,
        expected=expected,
        found=found,
        difference=difference or {},
        fields=[],
        passage=PRICE,
        contract=contract,
    )


def _check(rule: Rule, finding: CaseFinding) -> CaseCheck:
    return CaseCheck(rule=rule, result=CheckOutcome.fail, findings=[finding])


CHECKS = [
    _check(
        Rule.K4,
        _finding(
            {"item": "P-204", "ordered": "50"}, {"item": "P-204", "quantity": "50"}
        ),
    ),
    _check(
        Rule.K5,
        _finding(
            {
                "unit_price": "118.00",
                "contract": "CT-031",
                "clause": "4.10",
                "page": 3,
            },
            {"unit_price": "123.90", "quantity": "12.345"},
            {"amount": "5.90", "percent": "5.00"},
            FindingContract(
                case_id=uuid.uuid4(),
                number="CT-031",
                amendment_number=0,
                clause="4.10",
                page=3,
            ),
        ),
    ),
    _check(
        Rule.K8,
        _finding({"due_date": "2026-11-17"}, {"due_date": "2026-11-17"}),
    ),
]


def judge(text: str) -> list[str]:
    return refusals(text, CHECKS, [])


@pytest.mark.parametrize(
    ("text", "code"),
    [
        # A number written in words
        ("O preço está na segunda página do contrato.", NUMBER),
        ("O preço vem do primeiro aditivo.", NUMBER),
        ("O preço vem do segundo aditivo.", NUMBER),
        ("O preço vale por um mês.", NUMBER),
        ("O preço vale por um ano.", NUMBER),
        ("A entrega atrasou uma semana.", NUMBER),
        ("O preço está meio real acima.", NUMBER),
        ("A nota cobra meia unidade a mais.", NUMBER),
        ("A diferença é de cinco ponto cinco por cento.", NUMBER),
        ("A diferença é de cinco vírgula nove milhões de reais.", NUMBER),
        ("O total foi de 50 mil.", NUMBER),
        ("A nota cobra sessenta-e-uma unidades.", NUMBER),
        # A short month and "dia um" are dates
        ("A nota vence em 5 de nov.", DATE),
        ("A nota vence em 3 de jan.", DATE),
        ("A nota vence em 3-nov.", DATE),
        ("A nota vence em 5 de dez.", DATE),
        ("Vence dia um.", DATE),
        ("Vence no dia dois.", DATE),
        # A mark that is not in the list
        ("A diferença é de 50 pontos percentuais.", NUMBER),
        ("A diferença é de 50 p.p.", NUMBER),
        ("A diferença é de 50 pp.", NUMBER),
        ("O preço é de 50 BRL.", NUMBER),
        ("O preço é de BRL 50.", NUMBER),
        ("O preço é de 50,00 R$.", NUMBER),
        ("São 50 de reais.", NUMBER),
        ("A diferença foi de R$ - 50.", NUMBER),
        ("A diferença foi de - R$ 50.", NUMBER),
        ("A diferença foi de –50 unidades.", NUMBER),
        ("A diferença foi de R$—50.", NUMBER),
        ("A diferença foi de --50 unidades.", NUMBER),
        ("A diferença é de % 50.", NUMBER),
        ("A quantidade é + 50.", NUMBER),
        ("A quantidade é = 50.", NUMBER),
        ("A quantidade é ~50.", NUMBER),
        ("A quantidade é 50 °.", NUMBER),
        ("A quantidade é # 50.", NUMBER),
        ("O preço foi de menos R$ 118,00.", NUMBER),
        ("A nota cobra menos de 50 unidades.", NUMBER),
        ("O total é de 118 k.", NUMBER),
        ("São 118 x 2 unidades.", NUMBER),
        # Two numbers side by side
        ("A nota cobra cinquenta e três, cinquenta unidades.", NUMBER),
        ("A nota cobra 50, 50 unidades.", NUMBER),
        ("A nota cobra 50 e 50 unidades.", NUMBER),
        ("A nota cobra 50 ponto 50 unidades.", NUMBER),
        ("A nota cobra 50 000 unidades.", NUMBER),
        # A letter of another alphabet
        ("O preço é de 5\u03bf reais.", NUMBER),
        # Letters and digits apart are one code
        ("O pedido é PO 50.", CODE),
        ("O contrato é CT – 118.", CODE),
        ("O item é P-204 B.", CODE),
        ("O item é P-204 e.", CODE),
        ("O item é p 50.", CODE),
        ("O item é n 50.", CODE),
        # The key of a value gives its kind, never its decimals
        ("A diferença é de R$ 4,10.", NUMBER),
        ("A diferença é de 4,10 unidades.", NUMBER),
        ("O total é de R$ 12,345.", NUMBER),
    ],
)
def test_a_false_form_is_refused(text: str, code: Refusal) -> None:
    assert code in judge(text)


@pytest.mark.parametrize(
    "text",
    [
        "O preço unitário é de **R$ 123,90**.",
        "O preço unitário é de R$ 123,90/unidade.",
        "O vencimento é **17 de novembro de 2026**.",
        "O vencimento é dezessete de novembro de dois mil e vinte e seis.",
        "O vencimento é 17/11/2026, na página 3.",
        "A quantidade é de 12,345 unidades.",
        "O item P-204 tem 50 unidades.",
        "A diferença é de R$ 5,90 por unidade, ou 5,00%.",
        "A diferença é de 5 por cento.",
        "Os preços são R$ 118,00 e R$ 123,90.",
        "O contrato CT 031 fixa o preço de R$ 118,00.",
        "A cláusula 4.10 do contrato CT 031 fixa o preço.",
        "Ver a cláusula 4.10 do contrato CT-031.",
        "Em primeiro lugar, o preço é de R$ 123,90.",
        "Segundo o contrato, o preço é de R$ 118,00.",
        "Segundo a política POL-03, o preço precisa de revisão.",
    ],
)
def test_a_true_form_is_proved(text: str) -> None:
    assert judge(text) == []


@pytest.mark.parametrize(
    "text",
    [
        "A cláusula 4.10 do contrato CT 032 fixa o preço.",
        "Ver a POL – 09.",
    ],
)
def test_a_code_written_apart_is_still_judged(text: str) -> None:
    assert CODE in judge(text)


def test_a_verb_of_two_sections_is_no_foreign_number() -> None:
    text = 'A seção 3.1 e a seção 3.1 dizem "O preço é livre".'

    assert judge(text) == [Refusal.false_quote]


@pytest.mark.parametrize("key", ["freight", "other_charges", "taxes", "discount"])
def test_a_negative_amount_of_the_invoice_is_money(key: str) -> None:
    check = _check(Rule.K3, _finding({}, {key: "-7.00"}))

    assert refusals("O valor é de R$ -7,00.", [check], []) == []


# Numbers written in parts, in a passage and in a text value, and one that is whole
IN_PARTS = _check(
    Rule.K4,
    CaseFinding(
        reason=None,
        expected={},
        found={"missing": "9 000 sheets"},
        difference={},
        fields=[],
        passage=Passage(
            id=uuid.uuid4(),
            policy_code="POL-07",
            section="3.6",
            text="São 70 000 caixas, 4 mil folhas, 6 mil 500 peças, R$ 5,9 milhões, "
            "8 e meio por cento, 60 vírgula 40, 80 centavos e 3 dias.",
        ),
        contract=None,
    ),
)


@pytest.mark.parametrize(
    "number",
    ["70", "0", "4", "6", "500", "5,9", "8", "60", "40", "80", "9"],
)
def test_a_part_of_a_number_of_a_passage_proves_nothing(number: str) -> None:
    text = f"São {number} unidades."

    assert refusals(text, [IN_PARTS], []) == [NUMBER]


def test_a_whole_number_of_the_same_passage_is_still_proved() -> None:
    assert refusals("São 3 unidades.", [IN_PARTS], []) == []


def test_a_place_is_said_only_in_the_allowed_phrase() -> None:
    text = "Em lugar do contrato, o preço é de R$ 123,90."

    assert judge(text) == [Refusal.approval_statement]


def test_a_text_that_is_too_long_is_not_read() -> None:
    assert judge("O preço mudou.".ljust(2000)) == []
    assert judge("R$ 1,00 foi pago. ".ljust(2001)) == [Refusal.too_long]


def test_a_hostile_text_raises_nothing() -> None:
    texts = [
        "1" * 1999,
        "1." * 999,
        "1" + "." * 1990 + "a",
        "- " * 999,
        "–" * 1999,
        "1" + " " * 1990 + "1",
        "a -" * 600,
        "**" * 999,
        "**a" * 600,
        "um " * 600,
        "dois " * 390 + "de maio de 2026",
        "1 e " * 499,
        "1, " * 600,
        "a1 " * 600,
        "p 1 " * 499,
        "r$ " * 600,
        "\ud800 50 \ud800",
        "ΑΒΓ 50 αβγ",
    ]
    for text in texts:
        assert isinstance(judge(text), list)
