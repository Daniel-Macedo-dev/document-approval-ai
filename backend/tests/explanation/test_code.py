"""The explanation written by code, over what the checks give."""

import re
from decimal import Decimal
from itertools import combinations
from typing import Any

import pytest

from app.checks import BUILT, CheckOutput, Facts
from app.checks.k1 import check_k1
from app.checks.k2 import check_k2
from app.checks.k3 import check_k3
from app.checks.k4 import check_k4
from app.checks.k5 import check_k5
from app.checks.k6 import check_k6
from app.checks.k7 import check_k7
from app.checks.k8 import check_k8
from app.explanation import by_code, explain, refusals
from app.explanation import code as written
from app.explanation.sentences import sentences
from app.flow.store import GIVEN_UP, NOT_RUN
from app.initial_data import PASSAGE, POLICIES_DIR
from app.schemas.cases import CaseCheck, CaseFinding, Passage
from app.statuses import (
    CaseStatus,
    CheckOutcome,
    Finding,
    Reason,
    Rule,
    RunStatus,
)
from tests.checks.labelled import BUYER, LIMIT_VALUES, PASSAGES, passage_id
from tests.checks.make import (
    FIELDS,
    INACTIVE,
    MISSING,
    OTHER,
    UNCLEAR,
    facts,
    no_erp,
    order,
    other,
    reading_of,
    receipt,
    term,
)
from tests.checks.test_k8 import NEW_PRICE, amendment, contract, invoice
from tests.explanation.test_guard import CHECKS, TOTAL

RULE = "Vale a POL-07, seção 3.2: uma pessoa precisa decidir."
STORY = (
    "A soma cobrada no pedido é de R$ 6.195,00, acima do máximo de R$ 6.018,00. "
    "A diferença para o total do pedido, de R$ 5.900,00, é de R$ 295,00 (5,00%). "
    f"{RULE}"
)

# The words of a comparison, in a text with no accents
COMPARES = re.compile(
    r"\b(?:abaixo|acima|antecipacao|antes|depois|maior|menor|mais|muda\w*|passa|passou|"
    r"ate|sob|sobre|entre|como)\b|"
    r"\b(?:e|sao|esta|estao) (?:(?:o|a|os|as) )?"
    r"(?:d[oa]s?|contratado|maximo|limite|recebido|permitido|conforme)\b|"
    r"\b(?:cobra|soma|pede) (?:o|a)\b.*\bd[oa]s?\b"
)
CHARGED = re.compile(
    r"a soma cobrada no pedido e de r\$ [0-9.,]+, acima do "
    r"(?:maximo de r\$ [0-9.,]+|total do pedido)\."
)


def only_the_charged_sentence_compares(text: str) -> bool:
    return all(
        CHARGED.fullmatch(sentence.text) or not COMPARES.search(sentence.text)
        for sentence in sentences(text)
    )


def k6(total: str = "6195.00", **parts: Any) -> CaseCheck:
    """K6 as the check gives it, with its passage written out."""
    output = check_k6(facts({"total": total}, **parts))
    findings = [
        CaseFinding(
            **finding.model_dump(exclude={"passage_id", "contract_term_id"}),
            passage=TOTAL,
            contract=None,
        )
        for finding in output.findings
    ]
    return CaseCheck(rule=Rule.K6, result=output.result, findings=findings)


# What k6 is given for each sentence that code can write
PARTS: dict[str, dict[str, Any]] = {
    "one invoice": {},
    "two invoices": {"total": "3100.00", "other_cases": [other(total="3000.00")]},
    "percent that rounds to zero": {
        "total": "5900.01",
        "limits": {**LIMIT_VALUES, "TOTAL_TOLERANCE_PERCENT": Decimal(0)},
    },
    "order of zero, with no percent": {"total": "10.00", "order": order(total="0")},
}


@pytest.mark.parametrize(
    ("parts", "text"),
    [
        pytest.param(PARTS["one invoice"], STORY, id="one invoice"),
        pytest.param(
            PARTS["two invoices"],
            "A soma cobrada no pedido é de R$ 6.100,00, acima do máximo de "
            "R$ 6.018,00. A diferença para o total do pedido, de R$ 5.900,00, "
            f"é de R$ 200,00 (3,39%). {RULE}",
            id="two invoices",
        ),
        pytest.param(
            PARTS["percent that rounds to zero"],
            "A soma cobrada no pedido é de R$ 5.900,01, acima do máximo de "
            "R$ 5.900,00. A diferença para o total do pedido, de R$ 5.900,00, "
            f"é de R$ 0,01. {RULE}",
            id="percent that rounds to zero",
        ),
        pytest.param(
            PARTS["order of zero, with no percent"],
            f"A soma cobrada no pedido é de R$ 10,00, acima do total do pedido. {RULE}",
            id="order of zero, with no percent",
        ),
    ],
)
def test_a_total_above_the_tolerance_is_told_and_proved(
    parts: dict[str, Any], text: str
) -> None:
    checks = [k6(**parts)]
    assert checks[0].result == CheckOutcome.fail

    told = by_code(checks)

    assert told.text == text
    assert only_the_charged_sentence_compares(told.text)
    assert told.source == "code"
    assert told.passages == [TOTAL]
    assert refusals(told.text, checks, told.passages) == []
    assert explain(checks) == told


def test_the_guard_proves_every_sentence_that_code_writes() -> None:
    reasons: set[Reason | None] = set()
    for name, parts in PARTS.items():
        checks = [k6(**parts)]

        told = by_code(checks)

        assert refusals(told.text, checks, told.passages) == [], (name, told.text)
        reasons |= {finding.reason for finding in checks[0].findings}

    # Proved by the test of each one
    reasons |= {reason for reason, _, _ in [*FAILS, *OTHERS]}
    # A new reason needs a sentence and a case here
    assert reasons == set(written._SENTENCES) == set(Reason)


def test_the_checks_that_pass_add_nothing_to_the_text() -> None:
    passing = CHECKS[0]  # K1

    told = explain([passing, k6()])

    assert told
    assert (told.text, told.passages) == (STORY, [TOTAL])


def test_no_text_when_every_check_passes() -> None:
    assert explain([CHECKS[0], k6("5900.00")]) is None


@pytest.mark.parametrize(
    ("beside", "fact"),
    [
        pytest.param(
            CHECKS[1],
            "Pela POL-03, seção 2.1, o preço unitário, de R$ 123,90, difere do preço "
            "do contrato, de R$ 118,00.",
            id="K5 price above the contract",
        ),
        pytest.param(
            CHECKS[3],
            "Pela POL-05, seção 2.2, o vencimento da nota, 16/12/2026, difere do "
            "vencimento do contrato, 17/12/2026.",
            id="K8 due too early",
        ),
    ],
)
def test_the_reasons_of_k5_and_k8_are_told_beside_k6(
    beside: CaseCheck, fact: str
) -> None:
    told = explain([beside, k6()])

    assert told
    assert told.text == (
        f"{fact} A soma cobrada no pedido é de R$ 6.195,00, acima do máximo de "
        f"R$ 6.018,00. {RULE}"
    )


@pytest.mark.parametrize("total", ["not a number", "5900,00"])
def test_a_total_that_cannot_be_checked_is_said_to_be_uncertain(total: str) -> None:
    check = k6(total)
    assert check.result == CheckOutcome.cannot_check

    told = explain([check])

    assert told
    assert told.text == f"Há um dado incerto. {RULE}"


REAL = {
    passage_id(path.stem, found[1]): Passage(
        id=passage_id(path.stem, found[1]),
        policy_code=path.stem,
        section=found[1],
        text=found[2],
    )
    for path in POLICIES_DIR.glob("POL-*.md")
    for line in path.read_text(encoding="utf-8").splitlines()
    if (found := PASSAGE.fullmatch(line.strip()))
}


def checked(rule: Rule, output: CheckOutput) -> CaseCheck:
    """A check as the screen shows it, with the passages of the policies."""
    findings = [
        CaseFinding(
            **finding.model_dump(exclude={"passage_id", "contract_term_id"}),
            passage=REAL[finding.passage_id],
            contract=None,
        )
        for finding in output.findings
    ]
    return CaseCheck(rule=rule, result=output.result, findings=findings)


def k1(changes: dict[str, object] | None = None, **parts: Any) -> CaseCheck:
    return checked(Rule.K1, check_k1(facts(changes, **parts)))


def k2(changes: dict[str, object] | None = None, **parts: Any) -> CaseCheck:
    return checked(Rule.K2, check_k2(facts(changes, **parts)))


def k3(changes: dict[str, object]) -> CaseCheck:
    return checked(Rule.K3, check_k3(facts(changes)))


def k7(**parts: Any) -> CaseCheck:
    return checked(Rule.K7, check_k7(facts(**parts)))


def vale(policy: str, sections: str) -> str:
    return f"Vale a {policy}, {sections}: uma pessoa precisa decidir."


SAME = "Outro documento parece ser o mesmo. "
# The file of the current document, under another number, and the other way round
COPY = other(fingerprint="f" * 64, number="1")
TWIN = other(number="000819")
SAME_FILE = k7(other_cases=[COPY])
SAME_NUMBER = k7(other_cases=[TWIN])


NOT_REGISTERED = k1({"supplier_cnpj": "00000014000101"}, supplier=None)
INACTIVE_SUPPLIER = k1(supplier=INACTIVE)
BUYERS_OWN = k1({"supplier_cnpj": BUYER}, supplier=None)
OTHER_RECIPIENT = k1({"recipient_cnpj": "15151515000100"})
NOT_FOUND = k2(order=None)
CLOSED = k2(order=order(status="closed"))
CANCELLED = k2(order=order(status="cancelled"))
OTHER_SUPPLIER = k2(order=order(supplier=OTHER))
TWO_ORDERS = k2({"order_number.2": "PO-4472"})
LINE_DIFFERS = k3({"lines.1.line_total": "5900.02", "total": "5900.02"})
TOTAL_DIFFERS = k3({"total": "5900.01"})
NEGATIVE = k3({"discount": "-10.00", "total": "5910.00"})
ZERO_TOTAL = k3(
    {"lines.1.quantity": "0", "lines.1.line_total": "0.00", "total": "0.00"}
)

FAILS: list[tuple[Reason, CaseCheck, str]] = [
    (
        Reason.not_registered,
        NOT_REGISTERED,
        "O fornecedor do documento está sem cadastro no ERP. "
        + vale("POL-01", "seção 2.1"),
    ),
    (
        Reason.inactive_supplier,
        INACTIVE_SUPPLIER,
        "O fornecedor do documento está inativo. " + vale("POL-01", "seção 2.1"),
    ),
    (
        Reason.buyers_own_cnpj,
        BUYERS_OWN,
        "O fornecedor do documento tem o CNPJ da própria empresa. "
        + vale("POL-01", "seção 2.4"),
    ),
    (
        Reason.other_recipient,
        OTHER_RECIPIENT,
        "O CNPJ do destinatário difere do CNPJ da empresa. "
        + vale("POL-01", "seção 3.1"),
    ),
    (
        Reason.order_not_found,
        NOT_FOUND,
        "O pedido citado no documento é inexistente no ERP. "
        + vale("POL-02", "seção 2.2"),
    ),
    (
        Reason.order_closed,
        CLOSED,
        "O pedido citado no documento está encerrado. " + vale("POL-02", "seção 2.2"),
    ),
    (
        Reason.order_cancelled,
        CANCELLED,
        "O pedido citado no documento está cancelado. " + vale("POL-02", "seção 2.2"),
    ),
    (
        Reason.other_supplier,
        OTHER_SUPPLIER,
        "O pedido citado no documento é de outro fornecedor. "
        + vale("POL-02", "seção 2.2"),
    ),
    (
        Reason.more_than_one_order,
        TWO_ORDERS,
        "O documento cita vários pedidos. " + vale("POL-02", "seção 2.1"),
    ),
    (
        Reason.line_total_differs,
        LINE_DIFFERS,
        "Na linha 1, o total informado, de R$ 5.900,02, difere do total calculado, "
        "de R$ 5.900,00. " + vale("POL-07", "seção 2.1"),
    ),
    (
        Reason.total_differs,
        TOTAL_DIFFERS,
        "O total informado na nota, de R$ 5.900,01, difere do total calculado, "
        "de R$ 5.900,00. " + vale("POL-07", "seção 2.2"),
    ),
    (
        Reason.negative_value,
        NEGATIVE,
        "A nota tem um valor negativo, de -R$ 10,00. " + vale("POL-07", "seção 2.3"),
    ),
    (
        Reason.total_not_above_zero,
        ZERO_TOTAL,
        "O total da nota é nulo. " + vale("POL-07", "seção 2.3"),
    ),
    (Reason.same_file, SAME_FILE, SAME + vale("POL-06", "seção 2.1")),
    (Reason.same_number, SAME_NUMBER, SAME + vale("POL-06", "seção 2.2")),
]


@pytest.mark.parametrize(
    ("reason", "check", "text"),
    [
        *(pytest.param(*case, id=case[0].value) for case in FAILS),
        pytest.param(Reason.total_above_tolerance, k6(), STORY, id="K6"),
    ],
)
def test_every_fail_reason_is_told_and_proved(
    reason: Reason, check: CaseCheck, text: str
) -> None:
    assert check.result == CheckOutcome.fail
    assert [finding.reason for finding in check.findings] == [reason]

    told = by_code([check])

    assert told.text == text
    assert 2 <= len(sentences(told.text)) <= 4
    assert only_the_charged_sentence_compares(told.text)
    assert refusals(told.text, [check], told.passages) == []
    assert explain([check]) == told


LINE_2: dict[str, object] = {
    "lines.2.item": "P-205",
    "lines.2.quantity": "1",
    "lines.2.unit_price": "10.00",
    "lines.2.line_total": "12.00",
}


@pytest.mark.parametrize(
    ("checks", "text"),
    [
        pytest.param(
            [k3({**LINE_2, "lines.1.line_total": "5900.02", "total": "5912.02"})],
            "Em várias linhas, o total informado difere do total calculado. "
            + vale("POL-07", "seção 2.1"),
            id="several lines",
        ),
        pytest.param(
            [k3({"freight": "-10.00", "discount": "-10.00"})],
            "A nota tem vários valores negativos. " + vale("POL-07", "seção 2.3"),
            id="several negative values",
        ),
        pytest.param(
            [k3({"discount": "5910.00", "total": "-10.00"})],
            "O total da nota é negativo, de -R$ 10,00. " + vale("POL-07", "seção 2.3"),
            id="negative total",
        ),
        pytest.param(
            [k3({"total": "0.00"})],
            "O total da nota é nulo; o total informado na nota difere do total "
            "calculado, de R$ 5.900,00. " + vale("POL-07", "seções 2.2 e 2.3"),
            id="zero total that differs",
        ),
        pytest.param(
            [
                k3(
                    {
                        "lines.1.quantity": "0",
                        "lines.1.line_total": "0.00",
                        "total": "10.00",
                    }
                )
            ],
            "O total informado na nota, de R$ 10,00, difere do total calculado. "
            + vale("POL-07", "seção 2.2"),
            id="zero calculated total",
        ),
        pytest.param(
            [CLOSED, CLOSED],
            "O pedido citado no documento está encerrado. "
            + vale("POL-02", "seção 2.2"),
            id="one clause written once",
        ),
        pytest.param(
            [INACTIVE_SUPPLIER, CLOSED, TOTAL_DIFFERS],
            "Pela POL-01, seção 2.1, o fornecedor do documento está inativo. "
            "Pela POL-02, seção 2.2, o pedido citado no documento está encerrado. "
            "Pela POL-07, seção 2.2, o total informado na nota, de R$ 5.900,01, "
            "difere do total calculado, de R$ 5.900,00. Uma pessoa precisa decidir.",
            id="three policies",
        ),
        pytest.param(
            [INACTIVE_SUPPLIER, CLOSED, TOTAL_DIFFERS, SAME_NUMBER],
            "Pela POL-01, seção 2.1, o fornecedor do documento está inativo; "
            "pela POL-02, seção 2.2, o pedido citado no documento está encerrado; "
            "pela POL-07, seção 2.2, o total informado na nota, de R$ 5.900,01, "
            "difere do total calculado, de R$ 5.900,00; "
            "pela POL-06, seção 2.2, outro documento parece ser o mesmo. "
            "Uma pessoa precisa decidir.",
            id="four policies",
        ),
        pytest.param(
            [k7(other_cases=[COPY, TWIN])],
            SAME + vale("POL-06", "seções 2.1 e 2.2"),
            id="same file and same number",
        ),
        pytest.param(
            [
                k7(
                    other_cases=[
                        COPY.model_copy(update={"status": CaseStatus.sent_back})
                    ]
                )
            ],
            SAME + vale("POL-06", "seção 3.1"),
            id="same file that was sent back",
        ),
        pytest.param(
            [k7(other_cases=[TWIN.model_copy(update={"status": CaseStatus.rejected})])],
            SAME + vale("POL-06", "seção 3.2"),
            id="number of a rejected document",
        ),
        pytest.param(
            [
                k7(
                    payables=[
                        {
                            "payable_id": 7,
                            "supplier_cnpj": "00000014000100",
                            "invoice_number": "000819",
                            "order_number": None,
                            "amount": "5900.00",
                            "payment_date": "2026-12-21",
                        }
                    ]
                )
            ],
            SAME + vale("POL-06", "seção 4.2"),
            id="number with a payable",
        ),
        pytest.param(
            [TOTAL_DIFFERS, k6()],
            "Pela POL-07, seção 2.2, o total informado na nota, de R$ 5.900,01, "
            "difere do total calculado, de R$ 5.900,00. "
            "A soma cobrada no pedido é de R$ 6.195,00, acima do máximo de "
            f"R$ 6.018,00. {RULE}",
            id="K6 beside K3",
        ),
        pytest.param(
            [INACTIVE_SUPPLIER, OTHER_RECIPIENT, CLOSED, TOTAL_DIFFERS, k6()],
            "Pela POL-01, seções 2.1 e 3.1, o fornecedor do documento está inativo; "
            "o CNPJ do destinatário difere do CNPJ da empresa; "
            "pela POL-02, seção 2.2, o pedido citado no documento está encerrado; "
            "pela POL-07, seção 2.2, o total informado na nota, de R$ 5.900,01, "
            "difere do total calculado, de R$ 5.900,00. "
            "A soma cobrada no pedido é de R$ 6.195,00, acima do máximo de "
            f"R$ 6.018,00. {RULE}",
            id="K6 beside three policies",
        ),
        pytest.param(
            [INACTIVE_SUPPLIER, k6("10.00", order=order(total="0"))],
            "Pela POL-01, seção 2.1, o fornecedor do documento está inativo. "
            "A soma cobrada no pedido é de R$ 10,00, acima do total do pedido. "
            f"{RULE}",
            id="order of zero beside K1",
        ),
    ],
)
def test_several_findings_are_told_and_proved(
    checks: list[CaseCheck], text: str
) -> None:
    told = by_code(checks)

    assert told.text == text
    assert only_the_charged_sentence_compares(told.text)
    assert refusals(told.text, checks, told.passages) == []
    assert explain(checks) == told


# One check for each fail reason of K1, K2, K3, K6 and K7
ONE_EACH = [*(check for _, check, _ in FAILS), k6()]
ORDER_OF_ZERO = k6("10.00", order=order(total="0"))


@pytest.mark.parametrize(
    "checks",
    [
        *(
            pytest.param(
                [first, second],
                id=f"{first.findings[0].reason}+{second.findings[0].reason}",
            )
            for first, second in combinations(ONE_EACH, 2)
        ),
        *(
            pytest.param(
                [check, ORDER_OF_ZERO], id=f"{check.findings[0].reason}+order of zero"
            )
            for check in ONE_EACH[:-1]
        ),
        pytest.param(ONE_EACH, id="all"),
        pytest.param([*ONE_EACH[:-1], ORDER_OF_ZERO], id="all, order of zero"),
        pytest.param([*ONE_EACH, *ONE_EACH], id="all, twice"),
    ],
)
def test_reasons_together_give_a_text_that_the_guard_passes(
    checks: list[CaseCheck],
) -> None:
    told = by_code(checks)

    assert only_the_charged_sentence_compares(told.text)
    assert refusals(told.text, checks, told.passages) == []
    assert 2 <= len(sentences(told.text)) <= 4
    # K6 among other reasons: the facts, the charged sum and the rule of K6
    if Rule.K6 in {check.rule for check in checks}:
        assert len(sentences(told.text)) == 3
    assert explain(checks) == told


def test_a_text_that_the_guard_refuses_is_not_given(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setitem(
        written._SENTENCES,
        Reason.total_above_tolerance,
        lambda *_: "A nota pode ser aprovada.",
    )

    assert explain([k6()]) is None
    assert "approval_statement" in caplog.text


def k4(changes: dict[str, object] | None = None, **parts: Any) -> CaseCheck:
    return checked(Rule.K4, check_k4(facts(changes, **parts)))


def k5(changes: dict[str, object] | None = None, **parts: Any) -> CaseCheck:
    values = {"issue_date": "2026-11-17", **(changes or {})}
    return checked(Rule.K5, check_k5(facts(values, **parts)))


def k8(given: Facts) -> CaseCheck:
    return checked(Rule.K8, check_k8(given))


# Every other reason: a check that gives it alone, and the fact that says it
OTHERS: list[tuple[Reason, CaseCheck, str]] = [
    (
        Reason.quantity_above_allowed,
        k4({"lines.1.quantity": "51"}),
        "A soma das quantidades de um item, de 51 unidades, difere do limite, de 50 "
        "unidades",
    ),
    (
        Reason.item_not_on_order,
        k4({"lines.1.item": "P-999"}),
        "O pedido não tem um item do documento",
    ),
    (
        Reason.quantity_not_above_zero,
        k4({"lines.1.quantity": "0"}),
        "Na linha 1, a quantidade é nula ou negativa",
    ),
    (
        Reason.price_above_contract,
        k5({"lines.1.unit_price": "123.90"}, contract_terms=[term()]),
        "O preço unitário, de R$ 123,90, difere do preço do contrato, de R$ 118,00",
    ),
    (
        Reason.contract_not_valid_on_date,
        k5({"issue_date": "2027-01-05"}, contract_terms=[term()]),
        "A data da nota, 05/01/2027, está fora da vigência do contrato",
    ),
    (
        Reason.due_too_early,
        k8(invoice("2026-12-16")),
        "O vencimento da nota, 16/12/2026, difere do vencimento do contrato, "
        "17/12/2026",
    ),
    (
        Reason.end_before_start,
        k8(contract({"valid_until": "2025-12-31"})),
        "As datas de início e fim da vigência estão invertidas",
    ),
    (
        Reason.price_not_above_zero,
        k8(contract({"lines.1.unit_price": "0"})),
        "Há um preço unitário nulo ou negativo",
    ),
    (
        Reason.negative_term,
        k8(contract({"payment_term_days": "-1"})),
        "O prazo de pagamento é negativo",
    ),
    (
        Reason.data_missing,
        k3({"total": MISSING}),
        "Falta um dado para a conferência",
    ),
    (Reason.data_unclear, k6("not a number"), "Há um dado incerto"),
    (
        Reason.erp_unavailable,
        checked(Rule.K1, check_k1(no_erp())),
        "Sem resposta do ERP, não foi possível conferir o fornecedor",
    ),
    (
        Reason.model_error,
        k1(status=RunStatus.model_error),
        "A leitura do documento falhou",
    ),
    (
        Reason.order_not_valid,
        k6(supplier=None),
        "Sem um pedido válido, não foi possível conferir o total no pedido",
    ),
    (
        Reason.no_supplier,
        k7(supplier=None),
        "Sem fornecedor identificado, não foi possível conferir a duplicidade",
    ),
    (
        Reason.no_delivery_record,
        k4(receipts=[]),
        "Não há registro de entrega de um item",
    ),
    (Reason.no_contract_price, k5(), "Não há preço de contrato para um item"),
    (
        Reason.contracts_disagree,
        k5(contract_terms=[term(), term("CT-032", price="120.00")]),
        "Há contratos com dados que diferem",
    ),
    (
        Reason.more_than_one_due_date,
        k8(invoice(changes={"due_date.2": "2026-12-20"})),
        "O documento cita vários vencimentos",
    ),
    (
        Reason.pages_not_read,
        k8(invoice(pages=(2, 1))),
        "Há páginas que não foram lidas",
    ),
    (
        Reason.too_many_items,
        k8(invoice(limits={**LIMIT_VALUES, "MAX_ITEMS_PER_DOCUMENT": Decimal(0)})),
        "O documento tem itens demais para a leitura completa",
    ),
    (
        Reason.no_approved_contract,
        k8(amendment(NEW_PRICE, terms=[])),
        "Falta o contrato que o aditivo cita",
    ),
]


@pytest.mark.parametrize(
    ("reason", "check", "fact"),
    [pytest.param(*case, id=case[0].value) for case in OTHERS],
)
def test_every_other_reason_is_told_and_proved(
    reason: Reason, check: CaseCheck, fact: str
) -> None:
    assert check.result != CheckOutcome.pass_
    assert [finding.reason for finding in check.findings] == [reason]
    passage = check.findings[0].passage

    told = by_code([check])

    rule = vale(passage.policy_code, f"seção {passage.section}")
    assert told.text == f"{fact}. {rule}"
    assert refusals(told.text, [check], told.passages) == []
    assert explain([check]) == told


def test_any_two_reasons_give_a_text_that_the_guard_passes() -> None:
    every = [*ONE_EACH, *(check for _, check, _ in OTHERS)]

    for pair in combinations(every, 2):
        assert explain(list(pair)), [check.findings[0].reason for check in pair]


@pytest.mark.parametrize(
    ("check", "what"),
    [
        pytest.param(checked(Rule.K2, check_k2(no_erp())), "o pedido", id="K2"),
        pytest.param(checked(Rule.K4, check_k4(no_erp())), "a quantidade", id="K4"),
        pytest.param(
            checked(Rule.K5, check_k5(no_erp({"issue_date": "2026-11-17"}))),
            "o preço",
            id="K5",
        ),
        pytest.param(
            checked(Rule.K6, check_k6(no_erp())), "o total no pedido", id="K6"
        ),
        pytest.param(checked(Rule.K7, check_k7(no_erp())), "a duplicidade", id="K7"),
        pytest.param(
            k8(invoice(erp_answered=False, supplier=None)),
            "o vencimento",
            id="K8 invoice",
        ),
        pytest.param(
            k8(amendment(NEW_PRICE, terms=[], erp_answered=False, supplier=None)),
            "o contrato",
            id="K8 amendment",
        ),
    ],
)
def test_what_could_not_be_checked_is_said_by_the_rule(
    check: CaseCheck, what: str
) -> None:
    told = explain([check])

    assert told
    assert f"em resposta do ERP, não foi possível conferir {what}." in told.text


def given_up(rule: Rule) -> CaseCheck:
    """A check of a case that was handed to a person without being run."""
    finding = Finding(
        reason=Reason.data_missing,
        expected={},
        found=NOT_RUN,
        fields=[],
        passage_id=PASSAGES[GIVEN_UP[rule]],
    )
    output = CheckOutput(result=CheckOutcome.cannot_check, findings=[finding])
    return checked(rule, output)


DATES: dict[str, object] = {"issue_date": "2026-11-17", "due_date": "2026-12-17"}
NEEDS_ERP = (Rule.K1, Rule.K2, Rule.K4, Rule.K5, Rule.K6, Rule.K7, Rule.K8)
TWO_LINES: dict[str, object] = {
    "lines.1.quantity": "51",
    "lines.2.item": "P-999",
    "lines.2.quantity": "1",
}


@pytest.mark.parametrize(
    "checks",
    [
        pytest.param([given_up(rule) for rule in Rule], id="given up"),
        pytest.param(
            [checked(rule, BUILT[rule](no_erp(DATES))) for rule in NEEDS_ERP],
            id="no ERP",
        ),
        pytest.param(
            [
                NOT_REGISTERED,
                NOT_FOUND,
                NEGATIVE,
                k4(TWO_LINES),
                k7(other_cases=[COPY], supplier=None),
            ],
            id="phrases beside negated facts",
        ),
    ],
)
def test_checks_of_many_kinds_give_a_short_text(checks: list[CaseCheck]) -> None:
    told = explain(checks)

    assert told
    assert 2 <= len(sentences(told.text)) <= 4
    assert refusals(told.text, checks, told.passages) == []


TWO_ITEMS = order(
    lines=[
        {"item": "P-204", "quantity": "50", "unit_price": "118.00"},
        {"item": "P-205", "quantity": "1", "unit_price": "10.00"},
    ]
)
SECOND_LINE: dict[str, object] = {"lines.2.item": "P-205", "lines.2.quantity": "2"}
TWICE: dict[str, object] = {"lines.2.item": "P-204", "lines.2.quantity": "1"}


@pytest.mark.parametrize(
    ("check", "text"),
    [
        pytest.param(
            k4(
                {**SECOND_LINE, "lines.1.quantity": "51"},
                order=TWO_ITEMS,
                receipts=[receipt("50"), receipt("1", "P-205")],
            ),
            "Em vários itens, a soma das quantidades difere do limite. "
            + vale("POL-04", "seção 2.1"),
            id="several items above",
        ),
        pytest.param(
            k4({**TWICE, "lines.1.quantity": "0", "lines.2.quantity": "-1"}),
            "Em várias linhas, a quantidade é nula ou negativa. "
            + vale("POL-04", "seção 2.4"),
            id="several quantities of zero or less",
        ),
        pytest.param(
            k5(
                {
                    "lines.1.unit_price": "123.90",
                    "lines.2.item": "P-205",
                    "lines.2.unit_price": "11.00",
                },
                contract_terms=[term(), term(item="P-205", price="10.00")],
            ),
            "Em várias linhas, o preço unitário difere do preço do contrato. "
            + vale("POL-03", "seção 2.1"),
            id="several prices above",
        ),
        pytest.param(
            k5(
                {
                    "issue_date": "2027-01-05",
                    "lines.2.item": "P-204",
                    "lines.2.unit_price": "118.00",
                },
                contract_terms=[term()],
            ),
            "A data da nota está fora da vigência do contrato. "
            + vale("POL-03", "seção 3.2"),
            id="several lines outside the validity",
        ),
        pytest.param(
            k4(
                {"lines.1.quantity": "51"},
                other_cases=[other(lines=[{"item": "P-204", "quantity": None}])],
            ),
            "Há um dado incerto em outro documento do pedido; a soma das quantidades "
            "de um item difere do limite, de 50 unidades. "
            + vale("POL-04", "seção 2.1"),
            id="a sum that another case may hide part of",
        ),
        pytest.param(
            k4(
                {"lines.1.quantity": "2"},
                order=order(
                    lines=[{"item": "P-204", "quantity": "1", "unit_price": "1.00"}]
                ),
                receipts=[receipt("1")],
            ),
            "A soma das quantidades de um item, de 2 unidades, difere do limite, de 1 "
            "unidade. " + vale("POL-04", "seção 2.1"),
            id="one unit",
        ),
        pytest.param(
            k7(other_cases=[COPY], supplier=None),
            "Outro documento parece ser o mesmo; sem fornecedor identificado, não foi "
            "possível conferir a duplicidade. " + vale("POL-06", "seções 2.1 e 2.2"),
            id="same file and no supplier",
        ),
    ],
)
def test_the_wording_of_several_findings(check: CaseCheck, text: str) -> None:
    told = explain([check])

    assert told
    assert told.text == text


@pytest.mark.parametrize(
    ("changes", "pages"),
    [
        pytest.param(
            {"lines.2.item": "P-204", "lines.2.quantity": UNCLEAR},
            (1, 1),
            id="a quantity not read",
        ),
        pytest.param({"lines.2.quantity": "1"}, (1, 1), id="an item not read"),
        pytest.param(
            {"lines.2.item": "P-204", "lines.2.quantity": "-1"},
            (1, 1),
            id="a quantity below zero",
        ),
        pytest.param({}, (3, 2), id="a page not read"),
    ],
)
def test_a_sum_that_leaves_a_quantity_out_is_not_said(
    changes: dict[str, object], pages: tuple[int, int]
) -> None:
    values: dict[str, object] = {**FIELDS, "lines.1.quantity": "51", **changes}
    given = facts(reading=reading_of(values, pages=pages))
    checks = [checked(rule, BUILT[rule](given)) for rule in (Rule.K4, Rule.K8)]

    told = explain(checks)

    assert told
    fact = "a soma das quantidades de um item difere do limite, de 50 unidades"
    assert fact in told.text
    assert "51" not in told.text


# Item, quantity, unit price and line total of each line
MOST_LINES: dict[int, tuple[object, ...]] = {
    1: ("P-204", "51", "999999.99", "1.00"),
    2: ("P-205", "1", "10.00", "10.00"),
    3: ("P-206", "0", "10.00", "0.00"),
    4: ("P-999", "0", "10.00", "0.00"),
    5: ("P-204", UNCLEAR, MISSING, "10.00"),
    6: ("P-204", MISSING, UNCLEAR, "10.00"),
}


def test_an_invoice_with_as_many_reasons_as_can_meet_has_a_text() -> None:
    """With the order passing, so that K4 and K6 judge. What is left out cannot
    meet these: it takes the place of one of them, or stops other checks.
    """
    keys = ("item", "quantity", "unit_price", "line_total")
    values: dict[str, object] = {
        **FIELDS,
        "number": MISSING,
        "recipient_cnpj": "15151515000100",
        "issue_date": "2026-11-17",
        "due_date": UNCLEAR,
        "due_date.2": "2026-12-20",
        "freight": "-10.00",
        "total": "-10.00",
    }
    for n, line in MOST_LINES.items():
        values |= {f"lines.{n}.{k}": v for k, v in zip(keys, line, strict=True)}
    given = facts(
        reading=reading_of(values, pages=(3, 2)),
        supplier=INACTIVE,
        order=order(
            lines=[
                {"item": "P-204", "quantity": "50", "unit_price": "118.00"},
                {"item": "P-205", "quantity": "1", "unit_price": "10.00"},
            ]
        ),
        contract_terms=[
            term(),
            term("CT-032", item="P-205", price="10.00", days=45),
            term("CT-033", item="P-205", price="12.00", days=None),
            term("CT-034", item="P-206", end="2026-06-30"),
        ],
        other_cases=[
            other(
                fingerprint="f" * 64,
                total="999999.99",
                lines=[{"item": "P-204", "quantity": None}],
            )
        ],
        limits={**LIMIT_VALUES, "MAX_ITEMS_PER_DOCUMENT": Decimal(1)},
    )
    checks = [checked(rule, BUILT[rule](given)) for rule in Rule]

    told = explain(checks, True)  # the longer wording of K6

    reasons = {f.reason for c in checks for f in c.findings if f.reason}
    assert len(reasons) == 21
    assert told  # so the guard passes it, its length included
    assert len(told.text) <= 2000
    assert 2 <= len(sentences(told.text)) <= 4


@pytest.mark.parametrize(
    ("check", "text"),
    [
        pytest.param(
            k6(),
            "A soma cobrada no pedido é de no mínimo R$ 6.195,00, acima do máximo de "
            f"R$ 6.018,00. {RULE}",
            id="above the maximum",
        ),
        pytest.param(
            ORDER_OF_ZERO,
            "A soma cobrada no pedido é de no mínimo R$ 10,00, acima do total do "
            f"pedido. {RULE}",
            id="order of zero",
        ),
    ],
)
def test_a_partial_sum_is_said_as_the_least(check: CaseCheck, text: str) -> None:
    told = explain([check], True)

    assert told
    assert told.text == text
    assert refusals(told.text, [check], told.passages) == []


def test_a_partial_sum_beside_another_reason() -> None:
    told = explain([CLOSED, k6()], True)

    assert told
    assert told.text == (
        "Pela POL-02, seção 2.2, o pedido citado no documento está encerrado. "
        "A soma cobrada no pedido é de no mínimo R$ 6.195,00, acima do máximo de "
        f"R$ 6.018,00. {RULE}"
    )
