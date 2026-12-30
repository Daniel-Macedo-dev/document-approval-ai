"""The guard of an explanation: every number, date and code comes from the findings."""

import uuid

import pytest

from app.explanation import Refusal, refusals
from app.schemas.cases import CaseCheck, CaseFinding, FindingContract, Passage
from app.statuses import CheckOutcome, Reason, Rule

VALE = "00000014000100"
NUMBER = [Refusal.foreign_number]
DATE = [Refusal.foreign_date]
CODE = [Refusal.foreign_code]


def passage(code: str, section: str, text: str) -> Passage:
    return Passage(id=uuid.uuid4(), policy_code=code, section=section, text=text)


PRICE = passage(
    "POL-03",
    "2.1",
    "A tolerância no preço unitário é de R$ 0,00: nenhum centavo acima do preço "
    "contratado é aceito sem revisão.",
)
TOTAL = passage(
    "POL-07",
    "3.2",
    "A diferença a maior em relação ao total do pedido é aceita até 2%, inclusive; "
    "acima disso, a nota precisa de revisão por uma pessoa.",
)

CHECKS = [
    CaseCheck(
        rule=Rule.K1,
        result=CheckOutcome.pass_,
        findings=[
            CaseFinding(
                reason=None,
                expected={"supplier": "active"},
                found={"supplier_cnpj": VALE, "status": "active"},
                difference={},
                fields=["supplier_cnpj"],
                passage=passage("POL-01", "2.1", "Só se compra de fornecedor ativo."),
                contract=None,
            )
        ],
    ),
    CaseCheck(
        rule=Rule.K5,
        result=CheckOutcome.fail,
        findings=[
            CaseFinding(
                reason=Reason.price_above_contract,
                expected={
                    "unit_price": "118.00",
                    "contract": "CT-031",
                    "clause": "4.1",
                    "page": 2,
                },
                found={"unit_price": "123.90", "item": "P-204", "quantity": "50"},
                difference={"amount": "5.90", "percent": "5.00"},
                fields=["lines.1.item", "lines.1.unit_price"],
                passage=PRICE,
                contract=FindingContract(
                    case_id=uuid.uuid4(),
                    number="CT-031",
                    amendment_number=0,
                    clause="4.1",
                    page=2,
                ),
            )
        ],
    ),
    CaseCheck(
        rule=Rule.K6,
        result=CheckOutcome.fail,
        findings=[
            CaseFinding(
                reason=Reason.total_above_tolerance,
                expected={"order_total": "5900.00", "maximum": "6018.00"},
                found={"charged": "6195.00", "order_number": "PO-4471"},
                difference={"amount": "295.00", "percent": "5.00"},
                fields=["total"],
                passage=TOTAL,
                contract=None,
            )
        ],
    ),
    CaseCheck(
        rule=Rule.K8,
        result=CheckOutcome.fail,
        findings=[
            CaseFinding(
                reason=Reason.due_too_early,
                expected={"due_date": "2026-12-17", "pages": 1},
                found={
                    "due_date": "2026-12-16",
                    "received_at": "2026-11-18T10:30:00+00:00",
                    "case_id": "6f1c2a9e-1111-4222-8333-944455556666",
                },
                difference={"days": 1, "amount": "-10.00"},
                fields=["due_date"],
                passage=passage(
                    "POL-05",
                    "2.2",
                    "A tolerância para antecipação do vencimento é de 0 dia.",
                ),
                contract=None,
            )
        ],
    ),
]


def judge(text: str) -> list[str]:
    return refusals(text, CHECKS, [])


@pytest.mark.parametrize(
    "text",
    [
        "O preço unitário de R$ 123,90 está R$ 5,90 acima dos R$ 118,00 do contrato.",
        "A diferença é de 5,00% e o total cobrado foi de R$ 6.195,00.",
        "O total de R$6.195,00 passa do máximo de R$ 6.018,00.",
        "O pedido PO-4471 (R$ 5.900,00) e o contrato CT-031 tratam do item P-204.",
        "O pedido PO4471 e o contrato CT-31 são os citados.",
        "Ver a cláusula 4.1, página 2, do contrato CT-031 e a seção 2.1 da POL-03.",
        "Conforme a regra K5 e o item 3.2 da POL-07.",
        "O vencimento é 16/12/2026, mas o contrato pede 17/12/2026.",
        "A nota foi recebida em 18 de novembro de 2026.",
        "Vence em dezesseis de dezembro de dois mil e vinte e seis.",
        "O vencimento correto é 2026-12-17.",
        "A diferença é de 5 por cento.",
        "O CNPJ do fornecedor é 00.000.014/0001-00.",
        "O CNPJ do fornecedor é 00000014000100.",
        "A diferença foi de R$ 10,00.",
        "A diferença foi de -R$ 10,00.",
        "A diferença foi de R$ -10,00.",
        "O preço passou do contratado, e uma pessoa precisa decidir.",
        "A sexta-feira não fixa a regra.",
        "A nota foi recebida no dia 18 de novembro de 2026.",
        "O contrato pede o vencimento no dia 17/12/2026.",
    ],
)
def test_a_true_explanation_is_proved(text: str) -> None:
    assert judge(text) == []


def test_the_phrase_about_another_document_is_proved() -> None:
    assert judge("Outro documento parece ser o mesmo.") == []


@pytest.mark.parametrize(
    "text",
    [
        "O preço cobrado é o mesmo do contrato.",
        "Não é verdade que outro documento parece ser o mesmo.",
    ],
)
def test_the_words_of_that_phrase_are_not_free(text: str) -> None:
    assert judge(text) == [Refusal.approval_statement]


@pytest.mark.parametrize(
    "text",
    [
        "O preço unitário é de R$ 125,00.",
        "Foram cobradas 51 unidades.",
        "Foram cobradas cinquenta e uma unidades.",
        "O total foi de sete mil reais.",
        "O total foi de 7 mil reais.",
        "O total foi de R$ 6,195 mil e quinhentos.",
        "O total foi de 6,195.00.",
        "O preço foi 123.90.",
        "A diferença é de dez por cento.",
        "A diferença é de 295%.",
        "A diferença é de meio por cento.",
        "A diferença é de dois e meio por cento.",
        "A quantidade cobrada foi 50%.",
        "Foram cobrados R$ 50 pelo item.",
        "Foram cobrados cinquenta reais.",
        "A diferença é de um real.",
        "Foram cobradas 50 000 unidades.",
        "Foi cobrada uma dúzia.",
        "Foi cobrado o dobro.",
        "Foi cobrada metade do pedido.",
        "Foram várias centenas de unidades.",
        "A diferença foi de R$ 10 mi.",
        "A diferença é de noventa centavos.",
        "Este é o terceiro problema.",
        "A diferença é de 5,9 centavos.",
        "A diferença é de R$ -5,90.",
        "Foram cobradas ５１ unidades.",
        "Foram cobradas 5\u200b1 unidades.",
        # Words are not calculated, even where the value is in the findings
        "O preço é de cento e vinte e três reais e noventa centavos.",
        "A diferença é de cinco reais e noventa centavos por unidade.",
        "A diferença é de cinco por cento.",
        "A tolerância é de dois por cento.",
        "Foram cobradas cinquenta unidades.",
        "O total foi de seis mil cento e noventa e cinco reais.",
        "O total foi de 6 195,00 reais.",
        "Antecipação de um dia.",
        "O total está acima, por meio de um pedido; uma pessoa precisa decidir.",
        "O primeiro dia da vigência conta.",
    ],
)
def test_a_foreign_number_is_refused(text: str) -> None:
    assert judge(text) == NUMBER


@pytest.mark.parametrize(
    "text",
    [
        "O vencimento é 18/12/2026.",
        "O vencimento é 18-12-2026.",
        "O vencimento é 18.12.2026.",
        "O vencimento é 2026-12-18.",
        "O vencimento é 31/02/2026.",
        "O vencimento é 16/12.",
        "O contrato vale até dezembro.",
        "Vence no dia 1º.",
        "Vence no dia 1.",
    ],
)
def test_a_foreign_date_is_refused(text: str) -> None:
    assert judge(text) == DATE


@pytest.mark.parametrize(
    "text",
    [
        "Vence no dia primeiro.",
        "Vence no dia primeiro de dezembro.",
        "Vence no dia dois.",
    ],
)
def test_a_day_in_words_without_a_full_date_is_refused_twice(text: str) -> None:
    assert judge(text) == NUMBER + DATE


@pytest.mark.parametrize(
    "text",
    [
        "O vencimento é 18 de dezembro de 2026.",
        "A nota é de primeiro de dezembro de 2026.",
        "O vencimento é dezoito de dezembro de dois mil e vinte e seis.",
    ],
)
def test_a_foreign_date_in_words_is_refused(text: str) -> None:
    assert judge(text) == DATE


def test_the_first_day_of_a_full_date_is_read_as_a_date() -> None:
    finding = CaseFinding(
        reason=None,
        expected={"due_date": "2026-12-01"},
        found={},
        difference={},
        fields=[],
        passage=PRICE,
        contract=None,
    )
    check = CaseCheck(rule=Rule.K8, result=CheckOutcome.pass_, findings=[finding])

    assert refusals("Vence no dia primeiro de dezembro de 2026.", [check], []) == []


@pytest.mark.parametrize(
    "text",
    [
        "O preço é US$ 123,90.",
        "O preço é U$S 123,90.",
        "O preço é USD 123,90.",
        "O preço é de 123,90 USD.",
        "O preço é $ 123,90.",
        "O preço é $123,90.",
        "O preço é de 123,90 $.",
        "O preço é € 123,90.",
        "O preço é €123,90.",
        "O preço é de 123,90 €.",
        "O preço é EUR 123,90.",
        "O preço é £ 123,90.",
        "O preço é de 123,90 euros.",
        "O preço é de um euro.",
        "O preço é de 123,90 dólares.",
        "Em dólar, o preço é 123,90.",
        "O preço é -US$ 10,00.",
    ],
)
def test_money_in_another_currency_is_refused(text: str) -> None:
    assert judge(text) == NUMBER


def test_a_currency_glued_to_its_value_is_refused() -> None:
    assert judge("O preço é US$123,90.") == NUMBER + CODE


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1" + "." * 1_900 + "a", CODE),
        ("1" + "." * 1_900 + "%%", NUMBER),
        ("1" + "-." * 900 + "a", CODE),
        ("1" * 1_900, NUMBER),
    ],
    ids=["dots", "dots and percent", "dashes", "digits"],
)
def test_a_long_chunk_is_read(text: str, expected: list[Refusal]) -> None:
    assert judge(text) == expected


def test_a_very_long_chunk_is_not_read() -> None:
    assert judge("1" + "." * 20_000 + "a") == [Refusal.too_long]


def test_a_partial_date_is_refused() -> None:
    # The day, 16, is not a value of the findings either
    assert judge("Vence em 16 de dezembro.") == NUMBER + DATE


@pytest.mark.parametrize(
    "text",
    [
        "O pedido é o PO-4472.",
        "O item é o P-205.",
        "O contrato é o CT-032.",
        "Conforme a regra K7.",
        "O CNPJ é 22.333.444/0001-00.",
        "O CNPJ é 22333444000100.",
        "A nota 000812A repete.",
    ],
)
def test_a_foreign_code_is_refused(text: str) -> None:
    assert judge(text) == CODE


def test_a_section_that_no_finding_cites_is_refused() -> None:
    assert judge("Ver a seção 4.3.") == [*NUMBER, Refusal.false_citation]


def test_a_policy_that_no_finding_cites_is_a_foreign_code() -> None:
    assert judge("Ver a POL-09.") == [*CODE, Refusal.false_citation]


@pytest.mark.parametrize("text", ["", "   ", "\n\t", "\u200b"])
def test_an_empty_text_is_refused(text: str) -> None:
    assert judge(text) == [Refusal.empty_text]


def test_every_broken_rule_is_given_once_in_a_fixed_order() -> None:
    text = "O PO-4472 e o PO-4473 vencem em 18/12/2026 e custam R$ 1,00 e R$ 2,00."

    assert judge(text) == [
        Refusal.foreign_number,
        Refusal.foreign_date,
        Refusal.foreign_code,
    ]


def test_two_broken_rules_give_both_codes() -> None:
    assert judge("O pedido PO-4472 foi cobrado em R$ 1,00.") == NUMBER + CODE


def test_a_value_inside_a_text_of_a_finding_is_proved() -> None:
    finding = CaseFinding(
        reason=Reason.no_delivery_record,
        expected={},
        found={"missing": "delivery of P-300"},
        difference={},
        fields=[],
        passage=PRICE,
        contract=None,
    )
    check = CaseCheck(
        rule=Rule.K4, result=CheckOutcome.cannot_check, findings=[finding]
    )

    assert refusals("Não há registro de entrega do P-300.", [check], []) == []


def test_a_passage_given_apart_is_not_a_source_of_values() -> None:
    other = passage("POL-04", "2.1", "A tolerância é de 7 unidades.")

    assert refusals("São 7 unidades.", CHECKS, [other]) == NUMBER


def test_with_no_findings_no_value_is_proved() -> None:
    assert refusals("São 50 unidades.", [], []) == NUMBER
    assert refusals("Uma pessoa precisa decidir.", [], []) == []
