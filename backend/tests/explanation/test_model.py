"""The explanation written by the model: what it is told, and when it is shown."""

import logging
import socket
import threading

import pytest

from app.core.config import settings
from app.explanation import explain, model
from app.explanation.code import facts
from app.schemas.cases import CaseCheck, Explanation
from app.statuses import CheckOutcome, Reason, Rule
from tests.explanation.stub import fake_model
from tests.explanation.test_code import STORY, k6
from tests.explanation.test_guard import CHECKS, passage

# Code writes one sentence more, which the guard does not ask for
PROVED = STORY.replace(
    "A diferença para o total do pedido, de R$ 5.900,00, é de R$ 295,00 (5,00%). ", ""
)


def told_by_code(checks: list[CaseCheck]) -> Explanation:
    coded = explain(checks)
    assert coded
    return coded


def inactive() -> CaseCheck:
    (finding,) = CHECKS[0].findings
    changed = finding.model_copy(update={"reason": Reason.inactive_supplier})
    return CaseCheck(rule=Rule.K1, result=CheckOutcome.fail, findings=[changed])


def test_the_model_is_told_the_facts_of_code_one_sentence_a_line() -> None:
    assert facts([CHECKS[0], k6()]) == [
        "A soma cobrada no pedido é de R$ 6.195,00, acima do máximo de "
        "R$ 6.018,00. [POL-07, seção 3.2]",
        "A diferença para o total do pedido, de R$ 5.900,00, é de R$ 295,00 (5,00%).",
    ]


def test_beside_another_reason_the_difference_is_not_told() -> None:
    assert facts([inactive(), k6()]) == [
        "O fornecedor do documento está inativo. [POL-01, seção 2.1]",
        "A soma cobrada no pedido é de R$ 6.195,00, acima do máximo de "
        "R$ 6.018,00. [POL-07, seção 3.2]",
    ]


def test_each_fact_of_a_policy_has_a_line_with_all_its_sections() -> None:
    (finding,) = inactive().findings
    other = finding.model_copy(
        update={
            "reason": Reason.other_recipient,
            "passage": passage("POL-01", "3.1", "O destinatário é a empresa."),
        }
    )
    check = CaseCheck(rule=Rule.K1, result=CheckOutcome.fail, findings=[finding, other])

    assert facts([check]) == [
        "O fornecedor do documento está inativo. [POL-01, seções 2.1 e 3.1]",
        "O CNPJ do destinatário difere do CNPJ da empresa. [POL-01, seções 2.1 e 3.1]",
    ]


def test_a_text_that_the_guard_proves_is_the_explanation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_model(monkeypatch, PROVED)
    checks = [k6()]
    coded = told_by_code(checks)

    told, call = model.by_model(checks, coded)

    assert told == Explanation(text=PROVED, source="model", passages=coded.passages)
    assert (call.step, call.status) == ("explanation", "ok")


@pytest.mark.parametrize(
    ("text", "code"),
    [
        pytest.param("A nota está aprovada.", "approval_statement", id="approval"),
        pytest.param("", "empty_text", id="empty"),
        pytest.param(
            PROVED.replace("6.195,00", "7.000,00"), "foreign_number", id="number"
        ),
    ],
)
def test_a_text_that_the_guard_refuses_is_neither_shown_nor_logged(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    text: str,
    code: str,
) -> None:
    fake_model(monkeypatch, text)
    checks = [k6()]
    coded = told_by_code(checks)
    heard: list[str] = []

    with caplog.at_level(logging.WARNING):
        told, call = model.by_model(checks, coded, heard=heard)

    assert told == coded
    assert call.status.startswith("refused by the guard: ")
    assert code in call.status
    assert code in caplog.text
    assert heard == [text]
    if text:
        assert text not in caplog.text


def test_a_section_that_only_a_passed_check_holds_is_not_cited(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_model(monkeypatch, PROVED.replace("seção 3.2", "seção 2.2"))
    (finding,) = CHECKS[0].findings
    held = finding.model_copy(
        update={"passage": passage("POL-07", "2.2", "O total é a soma das linhas.")}
    )
    passed = CaseCheck(rule=Rule.K3, result=CheckOutcome.pass_, findings=[held])
    checks = [passed, k6()]
    coded = told_by_code(checks)

    told, call = model.by_model(checks, coded)

    assert told == coded
    assert "false_citation" in call.status


def test_a_nul_character_never_reaches_the_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_model(monkeypatch, f"{PROVED}\x00")
    checks = [k6()]

    told, _ = model.by_model(checks, told_by_code(checks))

    assert told.text == PROVED


def test_a_cut_answer_leaves_the_text_of_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_model(monkeypatch, PROVED, done_reason="length")
    checks = [k6()]
    coded = told_by_code(checks)

    told, call = model.by_model(checks, coded)

    assert (told, call.status) == (coded, "the answer was cut")


def test_a_model_that_takes_too_long_leaves_the_text_of_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_model(monkeypatch, PROVED, seconds=30)
    monkeypatch.setattr(model, "TIMEOUT_SECONDS", 0.5)
    checks = [k6()]
    coded = told_by_code(checks)

    told, call = model.by_model(checks, coded)

    assert (told, call.status) == (coded, "the model took too long")


def live(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    monkeypatch.setattr(settings, "MODEL_MODE", "live")
    monkeypatch.setattr(settings, "OLLAMA_URL", url)


def test_a_model_server_that_is_off_leaves_the_text_of_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
    live(monkeypatch, f"http://127.0.0.1:{port}")  # closed: nothing listens
    checks = [k6()]
    coded = told_by_code(checks)

    told, call = model.by_model(checks, coded)

    assert (told, call.status) == (coded, "the model does not answer")


def cut_off(server: socket.socket) -> None:
    """Takes one request, sends the start of an answer and closes."""
    connection, _ = server.accept()
    with connection, connection.makefile("rb") as request:
        length = 0
        while (line := request.readline().strip()) != b"":
            name, _, value = line.partition(b":")
            if name.lower() == b"content-length":
                length = int(value)
        request.read(length)
        part = (
            b'{"model":"qwen3.5:4b","done":false,'
            b'"message":{"role":"assistant","content":"{\\"text\\": \\"A soma"}}\n'
        )
        connection.sendall(
            b"HTTP/1.1 200 OK\r\nContent-Type: application/x-ndjson\r\n"
            b"Transfer-Encoding: chunked\r\n\r\n%x\r\n%s\r\n" % (len(part), part)
        )


def test_a_connection_lost_in_an_answer_leaves_the_text_of_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(30)
        live(monkeypatch, f"http://127.0.0.1:{server.getsockname()[1]}")
        answering = threading.Thread(target=cut_off, args=(server,), daemon=True)
        answering.start()
        checks = [k6()]
        coded = told_by_code(checks)

        told, call = model.by_model(checks, coded)
        answering.join(30)

    assert (told, call.status) == (coded, "the model does not answer")
