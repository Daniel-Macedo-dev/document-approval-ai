"""The step that explains, with the model: no test reaches a model server."""

import socket
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.flow import graph
from app.statuses import Role
from tests.explanation.stub import fake_model
from tests.flow import test_approve as approval
from tests.flow.story import Person, Readings, reading_of, run_jobs, sql
from tests.flow.test_approve import failed, for_review
from tests.flow.test_decide import PAUSED, graph_of, order_total
from tests.flow.test_explain import GOOD, MODEL_CALLS, TEXT, above_the_order

# The same queue, files, contracts and people as the tests of an approval
libraries, clean = approval.libraries, approval.clean
ana, readings = approval.ana, approval.readings

# The case of two reasons, as code tells it
TWO_REASONS = (
    "Pela POL-01, seção 3.1, o CNPJ do destinatário difere do CNPJ da empresa. "
    "Pela POL-07, seção 2.2, o total informado na nota, de R$ 5.900,01, difere "
    "do total calculado, de R$ 5.900,00. Uma pessoa precisa decidir."
)
TWO_CHANGES = {"recipient_cnpj": "15151515000100", "total": "5900.01"}


def source_and_text(case: dict[str, Any]) -> tuple[str, str]:
    told = case["explanation"]
    return told["source"], told["text"]


def recorded(monkeypatch: pytest.MonkeyPatch) -> None:
    """The model is on, and answers only what was recorded from the real one."""
    monkeypatch.setattr(settings, "EXPLANATION_BY_MODEL", True)
    monkeypatch.setattr(settings, "MODEL_MODE", "recorded")


@pytest.mark.usefixtures("erp")
def test_the_model_is_off_unless_it_is_switched_on(
    readings: Readings, ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    called: list[object] = []
    monkeypatch.setattr(graph, "by_model", lambda *args: called.append(args))

    case = ana.case(above_the_order(ana, readings))

    assert settings.EXPLANATION_BY_MODEL is False
    assert source_and_text(case) == ("code", TEXT)
    assert called == []
    assert sql(MODEL_CALLS) == []


@pytest.mark.usefixtures("erp")
def test_a_recorded_answer_that_the_guard_proves_is_the_text(
    readings: Readings, ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorded(monkeypatch)

    case = ana.case(above_the_order(ana, readings))

    assert sql(MODEL_CALLS) == [("explanation", "ok")]
    assert sql("SELECT cost::text FROM model_call") == [("0.00",)]
    (k6,) = [check for check in case["checks"] if check["rule"] == "K6"]
    assert case["explanation"]["source"] == "model"
    assert case["explanation"]["passages"] == [k6["findings"][0]["passage"]]


@pytest.mark.usefixtures("erp")
def test_a_recorded_answer_that_the_guard_refuses_is_not_shown(
    readings: Readings, ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorded(monkeypatch)

    case_id = for_review(ana, readings, reading_of("inv-12", **TWO_CHANGES))

    case = ana.case(case_id)
    assert failed(case) == {"K1": "other_recipient", "K3": "total_differs"}
    ((step, status),) = sql(MODEL_CALLS)
    assert step == "explanation"
    assert status.startswith("refused by the guard: ")
    assert source_and_text(case) == ("code", TWO_REASONS)


@pytest.mark.usefixtures("erp")
def test_a_refused_text_leaves_the_one_of_code_and_says_why(
    readings: Readings, ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_model(monkeypatch, "A nota está aprovada.")

    case = ana.case(above_the_order(ana, readings))

    assert source_and_text(case) == ("code", TEXT)
    assert sql(MODEL_CALLS) == [
        ("explanation", "refused by the guard: approval_statement")
    ]


@pytest.mark.usefixtures("erp")
def test_a_model_server_that_is_off_leaves_the_text_of_code(
    readings: Readings, ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
    monkeypatch.setattr(settings, "EXPLANATION_BY_MODEL", True)
    monkeypatch.setattr(settings, "MODEL_MODE", "live")
    monkeypatch.setattr(settings, "OLLAMA_URL", f"http://127.0.0.1:{port}")

    case = ana.case(above_the_order(ana, readings))

    assert source_and_text(case) == ("code", TEXT)
    assert sql(MODEL_CALLS) == [("explanation", "the model does not answer")]


@pytest.mark.usefixtures("erp")
def test_a_step_that_runs_a_second_time_does_not_ask_the_model_again(
    readings: Readings, ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = fake_model(monkeypatch, GOOD)
    real = graph.explain_step

    def cut_after_its_commit(state: graph.State) -> None:
        real(state)
        raise RuntimeError("cut off after its commit")

    monkeypatch.setattr(graph, "explain_step", cut_after_its_commit)
    order_total(5000)
    case_id = readings.send(ana, reading_of("inv-12"))
    run_jobs()  # the job is to be tried again, in a moment
    monkeypatch.setattr(graph, "explain_step", real)

    sql("UPDATE procrastinate_jobs SET scheduled_at = NULL")  # not in 10 seconds
    run_jobs()

    assert graph_of(case_id) == PAUSED
    assert len(asked) == 1
    assert ana.case(case_id)["explanation"]["text"] == GOOD
    assert sql(MODEL_CALLS) == [("explanation", "ok")]


@pytest.mark.usefixtures("erp")
def test_people_decide_while_the_model_writes(
    client: TestClient,
    readings: Readings,
    ana: Person,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    case_id = above_the_order(ana, readings)
    other = for_review(ana, readings, reading_of("inv-01"))
    sql("UPDATE run SET explanation = NULL WHERE case_id = :id", id=case_id)
    writing, write_on = threading.Event(), threading.Event()

    def hold(_: int) -> None:
        writing.set()
        assert write_on.wait(60)

    fake_model(monkeypatch, GOOD, hold=hold)
    bruno = Person(client, Role.reviewer)

    with ThreadPoolExecutor(2) as pool:
        try:
            step = pool.submit(graph.explain_step, {"case_id": case_id})
            assert writing.wait(60)
            page = bruno.case(case_id)
            # Each in a thread with a limit: a lock held by the step would stop it
            another = pool.submit(bruno.approve, other, None, "reject").result(30)
            this = pool.submit(
                bruno.approve, case_id, page["seen_fingerprint"], "pass_to_approver"
            ).result(30)
        finally:
            write_on.set()
        step.result(timeout=60)

    assert page["explanation"] is None
    assert another.status_code == 200, another.text
    assert this.status_code == 200, this.text
    case = bruno.case(case_id)
    assert case["status"] == "waiting_approval"
    assert case["explanation"]["text"] == GOOD


@pytest.mark.usefixtures("erp")
def test_the_model_is_told_nothing_that_the_document_says(
    readings: Readings, ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = fake_model(monkeypatch, "A nota está aprovada.")
    reading = reading_of(
        "inv-12",
        supplier_name="Fornecedora Marcador Alfa",
        lines__1__description="Marcador Beta do item",
        **TWO_CHANGES,
    )

    case_id = for_review(ana, readings, reading)

    (prompt,) = asked
    assert prompt.endswith(
        "<document>\n"
        "O CNPJ do destinatário difere do CNPJ da empresa. [POL-01, seção 3.1]\n"
        "O total informado na nota, de R$ 5.900,01, difere do total calculado, "
        "de R$ 5.900,00. [POL-07, seção 2.2]\n"
        "</document>"
    )
    for said in (
        "Marcador",
        "P-204",
        "4471",  # the order
        "000819",  # the invoice
        "00000014000100",
        "15151515000100",
        case_id,
    ):
        assert said not in prompt
