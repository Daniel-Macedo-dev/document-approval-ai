"""The step that stores why a case waits, after its route."""

import json
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any, NoReturn

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlmodel import Session, select, text

from app.checks import CheckOutput
from app.core.db import engine
from app.flow import erp as erp_client
from app.flow import graph
from app.flow.store import save_checks
from app.flow.view import case_view
from app.models import CheckResult, User, WorkCase
from app.schemas.cases import CaseCheck, Explanation
from app.statuses import CheckOutcome, Finding, Role, Rule
from tests.explanation.stub import fake_model
from tests.flow import test_approve as approval
from tests.flow.story import (
    Person,
    Readings,
    a_pdf,
    reading_of,
    recover,
    run_jobs,
    sql,
)
from tests.flow.test_approve import failed, for_review, refused
from tests.flow.test_decide import PAUSED, graph_of, jobs_of, order_total

# The same queue, files, contracts and people as the tests of an approval
libraries, clean = approval.libraries, approval.clean
ana, carla, readings = approval.ana, approval.carla, approval.readings

# inv-12 charges R$ 5.900,00: above the tolerance of an order of R$ 5.000,00
TEXT = (
    "A soma cobrada no pedido é de R$ 5.900,00, acima do máximo de R$ 5.100,00. "
    "A diferença para o total do pedido, de R$ 5.000,00, é de R$ 900,00 (18,00%). "
    "Vale a POL-07, seção 3.2: uma pessoa precisa decidir."
)
NO_TEXT = "SELECT explanation IS NULL FROM run"
STORED = "SELECT explanation FROM run"
MODEL_CALLS = "SELECT step, status FROM model_call"
# A text of the model that the guard proves, shorter than the one of code
GOOD = (
    "A soma cobrada no pedido é de R$ 5.900,00, acima do máximo de R$ 5.100,00. "
    "Vale a POL-07, seção 3.2: uma pessoa precisa decidir."
)
# What is said of a case that K7 stopped, with the section of its rule
SAME = (
    "Outro documento parece ser o mesmo. "
    "Vale a POL-06, seção {}: uma pessoa precisa decidir."
)


def above_the_order(sender: Person, readings: Readings) -> str:
    """A case where K6 alone fails, taken as far as it goes."""
    order_total(5000)
    case_id = for_review(sender, readings, reading_of("inv-12"))
    assert failed(sender.case(case_id)) == {"K6": "total_above_tolerance"}
    return case_id


def charge_again(case_id: str) -> None:
    """A re-check that finds R$ 5.950,00 charged in K6."""
    with Session(engine) as session:
        run_id = session.get_one(WorkCase, uuid.UUID(case_id)).current_run_id
        assert run_id
        query = select(CheckResult).where(
            CheckResult.run_id == run_id, CheckResult.rule == Rule.K6
        )
        finding = Finding.model_validate(session.exec(query).one().findings[0])
        new = finding.model_copy(update={"found": {"charged": "5950.00"}})
        output = CheckOutput(result=CheckOutcome.fail, findings=[new])
        save_checks(session, run_id, {Rule.K6: output})
        session.commit()


def counted_texts(monkeypatch: pytest.MonkeyPatch) -> list[Explanation | None]:
    """What the step is given by `explain`, one entry for each time it asks."""
    real = graph.explain
    made: list[Explanation | None] = []

    def explain(checks: list[CaseCheck], partial: bool = False) -> Explanation | None:
        made.append(real(checks, partial))
        return made[-1]

    monkeypatch.setattr(graph, "explain", explain)
    return made


def killed(*_: object) -> NoReturn:
    raise RuntimeError("killed before the explanation")


def wait_until_blocked(count: int) -> None:
    """Until this many sessions of the database wait for a lock."""
    query = (
        "SELECT count(*) FROM pg_stat_activity"
        " WHERE datname = current_database() AND wait_event_type = 'Lock'"
    )
    deadline = time.monotonic() + 20
    while sql(query)[0][0] < count:
        assert time.monotonic() < deadline, "nobody came to wait for the lock"
        time.sleep(0.05)


@pytest.mark.usefixtures("erp")
def test_a_waiting_case_says_why(readings: Readings, ana: Person) -> None:
    case = ana.case(above_the_order(ana, readings))

    (k6,) = [check for check in case["checks"] if check["rule"] == "K6"]
    assert case["explanation"] == {
        "text": TEXT,
        "source": "code",
        "passages": [k6["findings"][0]["passage"]],
    }
    assert graph_of(case["id"]) == PAUSED


@pytest.mark.usefixtures("erp")
def test_a_price_above_the_contract_is_told_beside_the_total(
    readings: Readings, ana: Person
) -> None:
    case = ana.case(for_review(ana, readings, reading_of("inv-01")))

    assert failed(case) == {
        "K5": "price_above_contract",
        "K6": "total_above_tolerance",
    }
    assert case["explanation"]["text"] == (
        "Pela POL-03, seção 2.1, o preço unitário, de R$ 123,90, difere do preço do "
        "contrato, de R$ 118,00. A soma cobrada no pedido é de R$ 6.195,00, acima do "
        "máximo de R$ 6.018,00. Vale a POL-07, seção 3.2: uma pessoa precisa decidir."
    )


@pytest.mark.usefixtures("erp")
def test_a_case_that_nothing_can_be_said_of_is_not_asked_again(
    readings: Readings, ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    made: list[list[CaseCheck]] = []
    # As when the guard refuses the text of code
    monkeypatch.setattr(graph, "explain", lambda checks, _: made.append(checks))

    case_id = for_review(ana, readings, reading_of("inv-01"))

    case = ana.case(case_id)
    assert len(made) == 1  # the step ran
    assert case["explanation"] is None
    assert sql(STORED) == [({},)]  # asked, and nothing can be said
    assert graph_of(case_id) == PAUSED

    recover()

    assert jobs_of(case_id) == []  # it is not asked again


@pytest.mark.usefixtures("erp")
def test_a_step_that_runs_a_second_time_keeps_the_one_text(
    readings: Readings, ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    made = counted_texts(monkeypatch)
    real = graph.explain_step

    def cut_after_its_commit(state: graph.State) -> None:
        real(state)
        raise RuntimeError("cut off after its commit")

    monkeypatch.setattr(graph, "explain_step", cut_after_its_commit)
    order_total(5000)
    case_id = readings.send(ana, reading_of("inv-12"))
    run_jobs()  # the job is to be tried again, in a moment
    monkeypatch.setattr(graph, "explain_step", real)
    assert graph_of(case_id) == (0, ("explain",))
    first = ana.case(case_id)

    sql("UPDATE procrastinate_jobs SET scheduled_at = NULL")  # not in 10 seconds
    run_jobs()

    second = ana.case(case_id)
    assert graph_of(case_id) == PAUSED
    assert len(made) == 1
    assert first["explanation"]["text"] == TEXT
    assert second["explanation"] == first["explanation"]
    assert second["status"] == "waiting_review"
    assert sql("SELECT count(*) FROM run") == [(1,)]


@pytest.mark.usefixtures("erp")
def test_several_reasons_are_told_in_one_text_that_a_second_run_keeps(
    readings: Readings, ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    made = counted_texts(monkeypatch)
    real = graph.explain_step

    def cut_after_its_commit(state: graph.State) -> None:
        real(state)
        raise RuntimeError("cut off after its commit")

    monkeypatch.setattr(graph, "explain_step", cut_after_its_commit)
    reading = reading_of("inv-12", recipient_cnpj="15151515000100", total="5900.01")
    case_id = readings.send(ana, reading)
    run_jobs()  # the job is to be tried again, in a moment
    monkeypatch.setattr(graph, "explain_step", real)
    assert graph_of(case_id) == (0, ("explain",))
    first = ana.case(case_id)

    sql("UPDATE procrastinate_jobs SET scheduled_at = NULL")  # not in 10 seconds
    run_jobs()

    second = ana.case(case_id)
    assert graph_of(case_id) == PAUSED
    assert len(made) == 1
    assert failed(second) == {"K1": "other_recipient", "K3": "total_differs"}
    assert first["explanation"]["text"] == (
        "Pela POL-01, seção 3.1, o CNPJ do destinatário difere do CNPJ da empresa. "
        "Pela POL-07, seção 2.2, o total informado na nota, de R$ 5.900,01, difere "
        "do total calculado, de R$ 5.900,00. Uma pessoa precisa decidir."
    )
    assert second["explanation"] == first["explanation"]
    assert sql("SELECT count(*) FROM run") == [(1,)]


@pytest.mark.usefixtures("erp")
def test_two_workers_at_once_store_one_text(
    readings: Readings, ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    case_id = above_the_order(ana, readings)
    sql("UPDATE run SET explanation = NULL")
    asked = fake_model(monkeypatch, GOOD)
    state: graph.State = {"case_id": case_id}

    # The holder is closed first, so a failure here cannot leave a worker waiting
    with ThreadPoolExecutor(2) as pool, Session(engine) as holder:
        query = text("SELECT id FROM work_case WHERE id = :id FOR UPDATE")
        holder.connection().execute(query, {"id": case_id})
        workers = [pool.submit(graph.explain_step, state) for _ in range(2)]
        wait_until_blocked(2)  # both made a text, and want to store it
        holder.rollback()
        for worker in workers:
            worker.result(timeout=60)

    assert len(asked) == 2  # with no lock, so each one asked
    assert ana.case(case_id)["explanation"]["text"] == GOOD
    assert sql(MODEL_CALLS) == [("explanation", "ok")]  # one of them stored


@pytest.mark.usefixtures("erp")
def test_a_worker_killed_before_the_text_leaves_it_to_the_next_run(
    readings: Readings, ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = fake_model(monkeypatch, GOOD)
    real = graph.explain
    monkeypatch.setattr(graph, "explain", killed)
    order_total(5000)
    case_id = readings.send(ana, reading_of("inv-12"))
    run_jobs()
    monkeypatch.setattr(graph, "explain", real)
    case = ana.case(case_id)  # the checks and the route are committed
    assert (case["status"], case["explanation"]) == ("waiting_review", None)
    assert failed(case) == {"K6": "total_above_tolerance"}
    # As a killed worker leaves it: its job is still "doing", with no worker
    sql("UPDATE procrastinate_jobs SET status = 'doing'")

    recover()
    run_jobs()

    assert ana.case(case_id)["explanation"]["text"] == GOOD
    assert len(asked) == 1
    assert sql(MODEL_CALLS) == [("explanation", "ok")]
    assert graph_of(case_id) == PAUSED


@pytest.mark.usefixtures("erp")
def test_a_page_opened_before_the_text_still_decides(
    client: TestClient,
    readings: Readings,
    ana: Person,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = graph.explain
    monkeypatch.setattr(graph, "explain", killed)
    order_total(5000)
    case_id = readings.send(ana, reading_of("inv-12"))
    run_jobs()
    bruno = Person(client, Role.reviewer)
    page = bruno.case(case_id)
    assert page["explanation"] is None
    monkeypatch.setattr(graph, "explain", real)
    sql("UPDATE procrastinate_jobs SET scheduled_at = NULL")  # not in 10 seconds
    run_jobs()
    assert bruno.case(case_id)["explanation"]["text"] == TEXT  # it came late

    answer = bruno.approve(case_id, page["seen_fingerprint"], "pass_to_approver")

    assert answer.status_code == 200, answer.text
    assert answer.json()["status"] == "waiting_approval"
    assert answer.json()["explanation"]["text"] == TEXT


@pytest.mark.usefixtures("erp")
def test_a_refused_decision_drops_the_text_of_the_older_amounts(
    readings: Readings, ana: Person, carla: Person, client: TestClient
) -> None:
    case_id = above_the_order(ana, readings)
    bruno = Person(client, Role.reviewer)
    page = bruno.case(case_id)
    order_total(4000)

    answer = bruno.approve(case_id, page["seen_fingerprint"], "pass_to_approver")

    assert refused(answer) == "data_changed"
    assert carla.case(case_id)["explanation"] is None
    assert sql(NO_TEXT) == [(True,)]

    recover()  # the refusal queued no job
    run_jobs()

    assert carla.case(case_id)["explanation"]["text"] == (
        "A soma cobrada no pedido é de R$ 5.900,00, acima do máximo de R$ 4.080,00. "
        "A diferença para o total do pedido, de R$ 4.000,00, é de R$ 1.900,00 "
        "(47,50%). Vale a POL-07, seção 3.2: uma pessoa precisa decidir."
    )
    assert graph_of(case_id) == PAUSED


@pytest.mark.usefixtures("erp")
def test_a_waiting_case_whose_job_was_lost_gets_its_text(
    readings: Readings, ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = graph.explain
    monkeypatch.setattr(graph, "explain", killed)
    order_total(5000)
    case_id = readings.send(ana, reading_of("inv-12"))
    run_jobs()
    monkeypatch.setattr(graph, "explain", real)
    sql("DELETE FROM procrastinate_jobs")
    # An old failed job is no reason to give up a case that has its route
    sql(
        "INSERT INTO procrastinate_jobs (queue_name, task_name, lock, status)"
        " VALUES ('default', 'process_case', :id, 'failed')",
        id=case_id,
    )

    recover()
    assert jobs_of(case_id) == ["failed", "todo"]
    run_jobs()

    case = ana.case(case_id)
    assert case["explanation"]["text"] == TEXT
    assert failed(case) == {"K6": "total_above_tolerance"}
    assert graph_of(case_id) == PAUSED


@pytest.mark.usefixtures("erp")
def test_a_step_that_always_raises_stops_being_tried(
    readings: Readings, ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(graph, "explain", killed)
    order_total(5000)
    case_id = readings.send(ana, reading_of("inv-12"))
    for _ in range(6):  # the first run of its job and the five retries
        sql("UPDATE procrastinate_jobs SET scheduled_at = NULL")
        run_jobs()

    assert sql(STORED) == [({},)]
    assert graph_of(case_id) == PAUSED
    assert jobs_of(case_id) == ["failed"]
    recover()
    assert jobs_of(case_id) == ["failed"]  # and no new one
    case = ana.case(case_id)
    assert (case["status"], case["explanation"]) == ("waiting_review", None)
    assert failed(case) == {"K6": "total_above_tolerance"}


def k7_passage(case: dict[str, Any]) -> dict[str, Any]:
    (k7,) = [check for check in case["checks"] if check["rule"] == "K7"]
    (finding,) = k7["findings"]
    passage: dict[str, Any] = finding["passage"]
    return passage


@pytest.mark.usefixtures("erp")
def test_the_text_tells_a_sender_nothing_of_the_case_of_another(
    readings: Readings, ana: Person, client: TestClient
) -> None:
    dora = Person(client, Role.sender)
    first = readings.send(dora, reading_of("inv-12"))
    run_jobs()
    sql("UPDATE work_case SET status = 'rejected' WHERE id = :id", id=first)

    case_id = for_review(ana, readings, reading_of("inv-12"))

    case = ana.case(case_id)
    assert failed(case) == {"K7": "same_number"}
    passage = k7_passage(case)
    assert passage["section"] == "2.2"
    assert case["explanation"] == {
        "text": SAME.format("2.2"),
        "source": "code",
        "passages": [passage],
    }
    told = json.dumps(case["explanation"])
    for hidden in (first, "000819", "rejected"):
        assert hidden not in told
    # The stored text is the one of everybody, though the finding cites section 3.2
    seen = Person(client, Role.reviewer).case(case_id)
    assert k7_passage(seen)["section"] == "3.2"
    assert seen["explanation"] == case["explanation"]


@pytest.mark.usefixtures("erp")
def test_the_same_file_again_does_not_tell_that_it_was_sent_back(
    readings: Readings, ana: Person, client: TestClient
) -> None:
    dora = Person(client, Role.sender)
    content = a_pdf()
    readings.by_content[content] = reading_of("inv-12")
    first = dora.upload(content).json()["case_id"]
    run_jobs()
    sql("UPDATE work_case SET status = 'sent_back' WHERE id = :id", id=first)

    case_id = ana.upload(content).json()["case_id"]
    run_jobs()

    case = ana.case(case_id)
    assert failed(case) == {"K7": "same_file"}
    passage = k7_passage(case)
    assert passage["section"] == "2.1"
    assert case["explanation"] == {
        "text": SAME.format("2.1"),
        "source": "code",
        "passages": [passage],
    }
    seen = Person(client, Role.reviewer).case(case_id)
    assert k7_passage(seen)["section"] == "3.1"
    assert seen["explanation"] == case["explanation"]


@pytest.mark.usefixtures("erp")
def test_a_second_run_keeps_the_one_text_of_a_duplicate(
    readings: Readings, ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = readings.send(ana, reading_of("inv-12"))
    run_jobs()
    # Rejected, so that it counts for K7 and not in the sums of K4 and K6
    sql("UPDATE work_case SET status = 'rejected' WHERE id = :id", id=first)
    made = counted_texts(monkeypatch)
    real = graph.explain_step

    def cut_after_its_commit(state: graph.State) -> None:
        real(state)
        raise RuntimeError("cut off after its commit")

    monkeypatch.setattr(graph, "explain_step", cut_after_its_commit)
    case_id = readings.send(ana, reading_of("inv-12"))
    run_jobs()  # the job is to be tried again, in a moment
    monkeypatch.setattr(graph, "explain_step", real)
    assert graph_of(case_id) == (0, ("explain",))
    before = ana.case(case_id)

    sql("UPDATE procrastinate_jobs SET scheduled_at = NULL")  # not in 10 seconds
    run_jobs()

    after = ana.case(case_id)
    assert graph_of(case_id) == PAUSED
    assert len(made) == 1
    assert before["explanation"]["text"] == SAME.format("2.2")
    assert after["explanation"] == before["explanation"]


@pytest.mark.usefixtures("erp")
def test_results_that_change_while_the_text_is_made_have_it_made_again(
    readings: Readings, ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    case_id = above_the_order(ana, readings)
    sql("UPDATE run SET explanation = NULL")
    writing, write_on = threading.Event(), threading.Event()

    def hold(call: int) -> None:
        if call == 1:
            writing.set()
            assert write_on.wait(60)

    newer = GOOD.replace("5.900,00", "5.950,00")
    asked = fake_model(monkeypatch, GOOD, newer, hold=hold)

    with ThreadPoolExecutor(2) as pool:
        try:
            step = pool.submit(graph.explain_step, {"case_id": case_id})
            assert writing.wait(60)
            pool.submit(charge_again, case_id).result(timeout=30)  # nothing is locked
        finally:
            write_on.set()
        step.result(timeout=60)

    assert len(asked) == 2
    assert ana.case(case_id)["explanation"]["text"] == newer  # never the older one
    assert sql(MODEL_CALLS) == [("explanation", "ok")]


@pytest.mark.usefixtures("erp")
def test_a_sum_that_leaves_out_an_invoice_is_said_as_the_least(
    readings: Readings, ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    # An earlier invoice of PO-4471 that counts, with no total to read
    unread = reading_of(
        "inv-12",
        number="000820",
        total="x",
        lines__1__quantity="1",
        lines__1__line_total="118.00",
    )
    for_review(ana, readings, unread)
    asked = fake_model(monkeypatch, GOOD)
    reading = reading_of(
        "inv-12",
        total="6100.00",
        lines__1__quantity="49",
        lines__1__line_total="5782.00",
    )

    case = ana.case(for_review(ana, readings, reading))

    assert failed(case) == {"K3": "total_differs", "K6": "total_above_tolerance"}
    assert case["explanation"]["text"] == (
        "Pela POL-07, seção 2.2, o total informado na nota, de R$ 6.100,00, difere "
        "do total calculado, de R$ 5.782,00. A soma cobrada no pedido é de no mínimo "
        "R$ 6.100,00, acima do máximo de R$ 6.018,00. Vale a POL-07, seção 3.2: uma "
        "pessoa precisa decidir."
    )
    assert case["explanation"]["source"] == "code"
    assert asked == []  # the model is not told that the sum is partial


@pytest.mark.usefixtures("erp")
def test_a_sum_without_the_total_of_the_invoice_itself_is_said_as_the_least(
    readings: Readings, ana: Person
) -> None:
    order_total(5000)
    for_review(ana, readings, reading_of("inv-12", number="000700"))

    case = ana.case(for_review(ana, readings, reading_of("inv-12", total="x")))

    assert "é de no mínimo R$ 5.900,00," in case["explanation"]["text"]


@pytest.mark.usefixtures("erp")
def test_a_sum_that_becomes_whole_while_the_text_is_made_has_it_made_again(
    readings: Readings, ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    order_total(5000)
    unread = reading_of("inv-12", number="000700", total="x", lines__1__quantity="0")
    first = for_review(ana, readings, unread)
    case_id = for_review(ana, readings, reading_of("inv-12"))
    sql("UPDATE run SET explanation = NULL")
    real = graph.explain
    asked: list[bool] = []

    def explain(checks: list[CaseCheck], partial: bool = False) -> Explanation | None:
        asked.append(partial)
        # The same findings from now on, and nothing is left out of the sum
        sql("UPDATE work_case SET status = 'rejected' WHERE id = :id", id=first)
        return real(checks, partial)

    monkeypatch.setattr(graph, "explain", explain)

    graph.explain_step({"case_id": case_id})

    assert asked == [True, False]
    assert ana.case(case_id)["explanation"]["text"] == TEXT


@pytest.mark.usefixtures("erp")
def test_a_number_found_beside_the_same_file_is_left_out_for_everybody(
    readings: Readings, ana: Person, client: TestClient
) -> None:
    dora = Person(client, Role.sender)
    content = a_pdf()
    readings.by_content[content] = reading_of("inv-12")
    same_file = dora.upload(content).json()["case_id"]
    run_jobs()
    sql("UPDATE work_case SET status = 'sent_back' WHERE id = :id", id=same_file)
    same_number = readings.send(dora, reading_of("inv-12"))
    run_jobs()
    sql("UPDATE work_case SET status = 'rejected' WHERE id = :id", id=same_number)

    case_id = ana.upload(content).json()["case_id"]
    run_jobs()

    seen = Person(client, Role.reviewer).case(case_id)
    (k7,) = [check for check in seen["checks"] if check["rule"] == "K7"]
    assert [f["reason"] for f in k7["findings"]] == ["same_file", "same_number"]
    case = ana.case(case_id)
    passage = k7_passage(case)
    assert passage["section"] == "2.1"
    # Sections 2.1 and 2.2 would tell the sender of the second case
    assert case["explanation"] == {
        "text": SAME.format("2.1"),
        "source": "code",
        "passages": [passage],
    }
    assert seen["explanation"] == case["explanation"]


@pytest.mark.usefixtures("erp")
def test_a_case_that_the_flow_gave_up_says_that_it_was_not_checked(
    readings: Readings, ana: Person
) -> None:
    case_id = readings.send(ana, reading_of("inv-12"))
    sql("UPDATE procrastinate_jobs SET attempts = 6")  # it came back too often
    run_jobs()

    case = ana.case(case_id)

    assert case["status"] == "waiting_review"
    assert case["explanation"]["text"] == (
        "Pela POL-01, seção 2.1, a conferência não foi feita; pela POL-02, seção 2.2, "
        "a conferência não foi feita; pela POL-07, seções 2.2 e 3.2, a conferência "
        "não foi feita; pela POL-04, seção 2.1, a conferência não foi feita; pela "
        "POL-03, seção 2.1, a conferência não foi feita; pela POL-06, seção 2.2, a "
        "conferência não foi feita; pela POL-05, seção 3.1, a conferência não foi "
        "feita. Uma pessoa precisa decidir."
    )


@pytest.mark.usefixtures("erp")
def test_a_case_checked_with_no_answer_of_the_erp_says_what_was_not_checked(
    readings: Readings, ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def no_answer(tool: str, /, **_: Any) -> Any:
        raise erp_client.ErpUnavailable(tool)

    monkeypatch.setattr(erp_client, "call", no_answer)
    case_id = readings.send(ana, reading_of("inv-12"))
    sql("UPDATE procrastinate_jobs SET attempts = 5")  # the last try of its job
    run_jobs()

    case = ana.case(case_id)

    assert case["status"] == "waiting_review"
    told = case["explanation"]["text"]
    for what in (
        "o fornecedor",
        "o pedido",
        "a quantidade",
        "o preço",
        "o total no pedido",
        "a duplicidade",
        "o vencimento",
    ):
        assert f"em resposta do ERP, não foi possível conferir {what}" in told
    cited = [(p["policy_code"], p["section"]) for p in case["explanation"]["passages"]]
    assert cited == [
        ("POL-01", "2.2"),
        ("POL-02", "2.2"),
        ("POL-04", "2.1"),
        ("POL-03", "2.1"),
        ("POL-07", "3.2"),
        ("POL-06", "2.2"),
        ("POL-05", "2.2"),
    ]


@pytest.mark.usefixtures("erp")
def test_a_re_check_between_two_reads_never_shows_the_text_of_older_findings(
    readings: Readings, ana: Person
) -> None:
    case_id = above_the_order(ana, readings)
    checked_again = False

    def check_again_once(*args: Any) -> None:
        nonlocal checked_again
        statement: str = args[2]
        read = "run.explanation" in statement or "check_result" in statement
        if read and not checked_again:
            checked_again = True  # before the re-check, which reads them too
            charge_again(case_id)

    with Session(engine) as session:
        case = session.get_one(WorkCase, uuid.UUID(case_id))
        user = session.get_one(User, ana.id)
        event.listen(engine, "after_cursor_execute", check_again_once)
        try:
            view = case_view(session, case, user)
        finally:
            event.remove(engine, "after_cursor_execute", check_again_once)

    assert checked_again
    (k6,) = [check for check in view.checks if check.rule == Rule.K6]
    charged = {"5900.00": "5.900,00", "5950.00": "5.950,00"}
    told = view.explanation
    assert told is None or charged[str(k6.findings[0].found["charged"])] in told.text
