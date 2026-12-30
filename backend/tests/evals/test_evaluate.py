import importlib.util
import json
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from app.core.config import settings
from app.reading import Reading, answer, recordings
from app.statuses import CheckOutcome, DocumentType, FieldState, Rule, RunStatus

ROOT = Path(__file__).parents[3]
FAULTY = "planted_faults_sent_as_consistent"
GOOD = "good_documents_sent_to_a_person"
# Scored by hand: inv-01, inv-04 and inv-06 are faulty, inv-02 and inv-05 are good
FIVE = ("inv-01", "inv-02", "inv-04", "inv-05", "inv-06")
ALL = tuple(f"inv-{number:02}" for number in range(1, 31))
NOT_ACCEPTED = "not the accepted result: "


@pytest.fixture
def gate(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> ModuleType:
    """The command, with its accepted result in a folder of the test."""
    monkeypatch.syspath_prepend(str(ROOT / "evals"))
    monkeypatch.setattr(settings, "MODEL_MODE", "recorded")
    monkeypatch.setattr(recordings, "DIRECTORY", ROOT / "data" / "recordings")
    path = ROOT / "evals" / "evaluate.py"
    spec = importlib.util.spec_from_file_location("evaluate", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "ACCEPTED", tmp_path / "accepted.json")
    return module


@pytest.fixture
def evaluate(gate: ModuleType, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """The command with any result accepted, for the tests of what it measures."""
    monkeypatch.setattr(gate, "unaccepted", lambda _: [])
    return gate


def change_pass_lines(
    evaluate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    change: Callable[[dict[str, Any]], object],
) -> None:
    """Points the command at a changed copy of the pass lines."""
    pass_lines = json.loads(evaluate.PASS_LINES.read_bytes())
    change(pass_lines)
    path = tmp_path / "pass_lines.json"
    path.write_bytes(json.dumps(pass_lines).encode())
    monkeypatch.setattr(evaluate, "PASS_LINES", path)


def take(
    evaluate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *names: str,
) -> Path:
    """Makes copies of some invoices the whole set."""

    def count(pass_lines: dict[str, Any]) -> None:
        pass_lines["kinds"]["invoice"]["documents"] = len(names)

    change_pass_lines(evaluate, monkeypatch, tmp_path, count)
    # arrival.json names these invoices only, and every document of another folder
    rows = [
        row
        for row in json.loads(evaluate.ARRIVAL.read_bytes())
        if not row["document"].startswith("invoices/")
        or row["document"].removeprefix("invoices/") in names
    ]
    arrival = tmp_path / "arrival.json"
    arrival.write_bytes(json.dumps(rows).encode())
    monkeypatch.setattr(evaluate, "ARRIVAL", arrival)
    folder = tmp_path / "invoices"
    for part, suffix in (("pdf", "pdf"), ("truth", "json")):
        (folder / part).mkdir(parents=True)
        for name in names:
            source = ROOT / "data" / "invoices" / part / f"{name}.{suffix}"
            shutil.copy(source, folder / part)
    monkeypatch.setattr(evaluate.measure_reading, "INVOICES", folder)
    return folder


def run(evaluate: ModuleType, out: Path) -> tuple[int, dict[str, Any]]:
    code = evaluate.main(["--out", str(out)])
    return code, json.loads((out / "result.json").read_bytes())


def test_a_wrong_critical_field_misses_the_line_and_is_named(
    evaluate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    folder = take(evaluate, monkeypatch, tmp_path, "inv-01")
    path = folder / "truth" / "inv-01.json"
    truth = json.loads(path.read_bytes())
    truth["fields"]["total"]["value"] = "1.00"
    path.write_bytes(json.dumps(truth).encode())

    code, result = run(evaluate, tmp_path / "out")

    assert code == 1
    line = result["kinds"]["invoice"]["lines"]["critical_fields"]
    assert (line["status"], line["right"], line["of"]) == ("missed", 5, 6)
    assert line["misses"] == {"inv-01": ["total"]}
    assert "miss invoice inv-01 critical_fields: total\n" in capsys.readouterr().out


def test_the_same_answers_give_the_same_bytes(
    evaluate: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    take(evaluate, monkeypatch, tmp_path, "inv-01", "inv-02")

    _, result = run(evaluate, tmp_path / "first")
    run(evaluate, tmp_path / "second")

    assert (result["lines"][FAULTY]["of"], result["lines"][GOOD]["of"]) == (1, 1)
    first = (tmp_path / "first" / "result.json").read_bytes()
    assert first == (tmp_path / "second" / "result.json").read_bytes()


def test_a_run_stopped_in_the_middle_leaves_no_result(
    evaluate: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    take(evaluate, monkeypatch, tmp_path, "inv-01", "inv-02")
    out = tmp_path / "out"
    out.mkdir()
    (out / "result.json").write_bytes(b"{}\n")
    read = evaluate.measure_reading.read

    def stop(name: str) -> object:
        if name == "inv-02":
            raise KeyboardInterrupt
        return read(name)

    monkeypatch.setattr(evaluate.measure_reading, "read", stop)

    code = evaluate.main(["--out", str(out)])

    assert code != 0
    assert not list(out.glob("result.json*"))


def test_a_missing_recorded_answer_is_a_problem(
    evaluate: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    take(evaluate, monkeypatch, tmp_path, "inv-01", "inv-02")
    monkeypatch.setattr(recordings, "DIRECTORY", tmp_path / "no-recordings")

    code, result = run(evaluate, tmp_path / "out")

    assert code == 1
    assert result["problems"] == {
        "invoice/inv-01": ["no recorded answer"],
        "invoice/inv-02": ["no recorded answer"],
    }
    assert result["kinds"]["invoice"]["lines"]["critical_fields"]["right"] == 0
    # Never consistent and never right; the good one is also a miss
    assert scored(result, FAULTY) == ("missed", 0, 1, {})
    misses = {"invoice/inv-02": ["no recorded answer"]}
    assert scored(result, GOOD) == ("missed", 0, 1, misses)


def test_an_unknown_field_state_counts_as_unclear(
    evaluate: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    take(evaluate, monkeypatch, tmp_path, "inv-01")
    read_document = evaluate.measure_reading.read_document

    async def strange(content: bytes, type: DocumentType) -> Reading:
        reading = await read_document(content, type)
        fields = [
            f.model_copy(update={"state": "maybe"}) if f.name == "total" else f
            for f in reading.fields
        ]
        return reading.model_copy(update={"fields": fields})

    monkeypatch.setattr(evaluate.measure_reading, "read_document", strange)

    code, result = run(evaluate, tmp_path / "out")

    assert code == 1
    assert result["problems"] == {
        "invoice/inv-01": ["unknown field state 'maybe' of total"]
    }
    lines = result["kinds"]["invoice"]["lines"]
    assert lines["all_fields"]["right"] == 0
    assert "total" in lines["all_fields"]["misses"]["inv-01"]
    assert lines["silent_values"]["count"] == 0


def test_the_committed_invoices_meet_the_measured_lines(
    evaluate: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, result = run(evaluate, tmp_path)

    assert code == 0
    printed = capsys.readouterr().out
    assert "invoice silent_values: none measured\n" in printed
    silent = result["kinds"]["invoice"]["lines"]["silent_values"]
    assert silent == {"status": "none measured", "count": 0, "values": {}}
    assert "invoice seconds: published median " in printed
    assert len(result["documents"]["invoice"]) == 30
    invoice = result["kinds"]["invoice"]["lines"]
    assert invoice["critical_fields"]["status"] == "met"
    assert invoice["all_fields"]["status"] == "met"
    counted = ("critical_fields", "check_fields", "all_fields")
    counts = [(invoice[key]["right"], invoice[key]["of"]) for key in counted]
    assert counts == [(178, 180), (761, 777), (918, 937)]
    faulty, good = result["lines"][FAULTY], result["lines"][GOOD]
    assert (faulty["status"], faulty["of"]) == ("met", 20)
    assert (good["status"], good["of"]) == ("met", 10)
    pass_lines = json.loads(evaluate.PASS_LINES.read_bytes())
    blocks = [(result["lines"], pass_lines["lines"])]
    blocks += [
        (result["kinds"][kind]["lines"], block["lines"])
        for kind, block in pass_lines["kinds"].items()
    ]
    for found, wanted in blocks:
        assert found.keys() == wanted.keys()
        for key, line in wanted.items():
            if not line["measured"]:
                assert found[key] == {"status": "not measured"}


def plant(folder: Path, name: str, faults: list[str]) -> None:
    """Changes the faults of a truth file, with the checks and route that go along."""
    path = folder / "truth" / f"{name}.json"
    truth = json.loads(path.read_bytes())
    truth["planted_faults"] = faults
    checks = dict.fromkeys(truth["expected_checks"], "pass")
    if faults:
        checks[next(iter(checks))] = "fail"
    truth["expected_checks"] = checks
    truth["expected_route"] = "waiting_review" if faults else "waiting_approval"
    path.write_bytes(json.dumps(truth).encode())


def scored(result: dict[str, Any], key: str) -> tuple[str, int, int, Any]:
    line = result["lines"][key]
    return line["status"], line["right"], line["of"], line["misses"]


def test_a_faulty_document_given_as_consistent_misses_the_line(
    evaluate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    folder = take(evaluate, monkeypatch, tmp_path, "inv-02", "inv-05")
    plant(folder, "inv-02", ["price_above_contract"])

    code, result = run(evaluate, tmp_path / "out")

    assert code == 1
    misses = {"invoice/inv-02": ["price_above_contract"]}
    assert scored(result, FAULTY) == ("missed", 0, 1, misses)
    assert scored(result, GOOD) == ("met", 1, 1, {})
    printed = capsys.readouterr().out
    assert f"miss invoice/inv-02 {FAULTY}: price_above_contract\n" in printed


def test_five_invoices_scored_by_hand(
    evaluate: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    folder = take(evaluate, monkeypatch, tmp_path, *FIVE)

    code, result = run(evaluate, tmp_path / "out")

    assert code == 0
    assert scored(result, FAULTY) == ("met", 3, 3, {})
    assert scored(result, GOOD) == ("met", 2, 2, {})
    # What the checks do with the saved reading, where it is not a pass
    failing = {
        "inv-01": {"K5": "fail", "K6": "fail"},
        "inv-02": {},
        "inv-04": {"K3": "cannot_check", "K4": "cannot_check", "K8": "fail"},
        "inv-05": {},
        "inv-06": {"K2": "fail", "K4": "cannot_check", "K6": "cannot_check"},
    }
    # The expected_checks of a truth file hold for a correct reading. The saved one
    # of inv-04 does not give a quantity as found, so what needs it cannot check
    misread = {"inv-04": {"K3": "cannot_check", "K4": "cannot_check"}}
    for name in FIVE:
        reading, _, _ = evaluate.measure_reading.read(name)
        outputs = evaluate.route.run(name, reading)
        found = {str(rule): str(output.result) for rule, output in outputs.items()}
        truth = json.loads((folder / "truth" / f"{name}.json").read_bytes())
        assert found == truth["expected_checks"] | misread.get(name, {})
        assert {k: v for k, v in found.items() if v != "pass"} == failing[name]
        if name == "inv-04":
            sure = {f.name for f in reading.fields if f.state == FieldState.found}
            assert "lines.1.quantity" not in sure


def test_the_checks_get_nothing_from_the_truth_file_of_the_document(
    evaluate: ModuleType,
) -> None:
    reading, _, _ = evaluate.measure_reading.read("inv-02")
    nothing_read = reading.model_copy(update={"fields": []})

    facts = evaluate.route.facts("inv-02", nothing_read)

    # Its truth file names a supplier with contracts and an order with receipts
    assert (facts.supplier, facts.order) == (None, None)
    assert (facts.receipts, facts.payables, facts.contract_terms) == ([], [], [])


def test_a_good_document_sent_to_a_person_is_named_with_its_checks(
    evaluate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    folder = take(evaluate, monkeypatch, tmp_path, "inv-01", "inv-02")
    plant(folder, "inv-01", [])

    code, result = run(evaluate, tmp_path / "out")

    assert code == 1
    misses = {"invoice/inv-01": ["K5", "K6"]}
    assert scored(result, GOOD) == ("missed", 1, 2, misses)
    assert f"miss invoice/inv-01 {GOOD}: K5, K6\n" in capsys.readouterr().out


def test_a_reading_that_did_not_finish_is_named_by_its_status(
    evaluate: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    take(evaluate, monkeypatch, tmp_path, "inv-02")
    read_document = evaluate.measure_reading.read_document

    async def unread(content: bytes, type: DocumentType) -> Reading:
        reading = await read_document(content, type)
        return reading.model_copy(
            update={"status": RunStatus.reading_error, "fields": []}
        )

    monkeypatch.setattr(evaluate.measure_reading, "read_document", unread)

    _, result = run(evaluate, tmp_path / "out")

    misses = {"invoice/inv-02": ["reading_error"]}
    assert scored(result, GOOD) == ("missed", 0, 1, misses)


def test_checks_that_raise_are_a_problem(
    evaluate: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def broken(*_: object) -> None:
        raise ValueError

    take(evaluate, monkeypatch, tmp_path, "inv-02")
    monkeypatch.setattr(evaluate.route, "run_checks", broken)

    code, result = run(evaluate, tmp_path / "out")

    assert code == 1
    assert result["problems"] == {
        "invoice/inv-02": ["the checks did not run (ValueError)"]
    }
    assert result["kinds"]["invoice"]["lines"]["all_fields"]["right"] == 0
    misses = {"invoice/inv-02": ["the checks did not run (ValueError)"]}
    assert scored(result, GOOD) == ("missed", 0, 1, misses)


def misread(
    evaluate: ModuleType, monkeypatch: pytest.MonkeyPatch, values: dict[str, str]
) -> None:
    """Puts wrong values with no sign of doubt into the reading of each document."""
    read_document = evaluate.measure_reading.read_document

    async def wrong(content: bytes, type: DocumentType) -> Reading:
        reading = await read_document(content, type)
        fields = [
            f.model_copy(update={"value": values[f.name]}) if f.name in values else f
            for f in reading.fields
        ]
        return reading.model_copy(update={"fields": fields})

    monkeypatch.setattr(evaluate.measure_reading, "read_document", wrong)


# The values of inv-02 are a total of 3270.00, the total of its order, and a due
# date 30 days after its issue on 2026-10-05, the term of its contract
@pytest.mark.parametrize(
    ("name", "value", "check"),
    [
        # K3: not the sum of the lines. K6 allows any total below the order's
        ("total", "1.00", "K3"),
        # K6: also more than 2% above the order
        ("total", "4000.00", "K3, K6"),
        # K8: before the date that the contract gives
        ("due_date", "2026-10-14", "K8"),
        # A later date than the contract's is allowed, so no check objects
        ("due_date", "2026-12-31", "none"),
    ],
)
def test_a_silent_value_names_the_checks_that_stop_it(
    evaluate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    name: str,
    value: str,
    check: str,
) -> None:
    take(evaluate, monkeypatch, tmp_path, "inv-02")
    misread(evaluate, monkeypatch, {name: value})

    _, result = run(evaluate, tmp_path / "out")

    assert result["problems"] == {}
    line = result["kinds"]["invoice"]["lines"]["silent_values"]
    assert (line["status"], line["count"]) == ("published", 1)
    silent = line["values"][f"inv-02/{name}"]
    assert silent["check"] == check
    printed = capsys.readouterr().out
    assert "invoice silent_values: published 1\n" in printed
    text = f"{silent['value']}; check: {check}"
    assert f"silent invoice inv-02/{name}: {text}\n" in printed
    assert silent["value"].startswith(f"got {value} ")


def test_silent_values_do_not_change_the_exit_code(
    evaluate: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    take(evaluate, monkeypatch, tmp_path, *FIVE)
    misread(evaluate, monkeypatch, {"due_date": "2027-12-31"})

    code, result = run(evaluate, tmp_path / "out")

    assert result["kinds"]["invoice"]["lines"]["silent_values"]["count"] > 0
    assert code == 0


def test_checks_that_raise_on_a_corrected_value_are_a_problem(
    evaluate: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def broken(*_: object) -> None:
        raise ValueError

    take(evaluate, monkeypatch, tmp_path, "inv-02")
    misread(evaluate, monkeypatch, {"total": "1.00"})
    monkeypatch.setattr(evaluate.route, "stopped_by", broken)

    code, result = run(evaluate, tmp_path / "out")

    assert code == 1
    assert result["problems"] == {
        "invoice/inv-02": ["the checks did not run (ValueError)"]
    }
    assert result["kinds"]["invoice"]["lines"]["silent_values"]["count"] == 0


def test_a_value_left_out_names_the_checks_that_stop_it(
    evaluate: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    read_document = evaluate.measure_reading.read_document

    async def left_out(content: bytes, type: DocumentType) -> Reading:
        reading = await read_document(content, type)
        fields = [f for f in reading.fields if f.name != "total"]
        return reading.model_copy(update={"fields": fields})

    take(evaluate, monkeypatch, tmp_path, "inv-02")
    monkeypatch.setattr(evaluate.measure_reading, "read_document", left_out)

    _, result = run(evaluate, tmp_path / "out")

    values = result["kinds"]["invoice"]["lines"]["silent_values"]["values"]
    assert values["inv-02/total"]["check"] == "K3, K6"


def test_two_runs_with_silent_values_give_the_same_bytes(
    evaluate: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    take(evaluate, monkeypatch, tmp_path, "inv-02")
    misread(evaluate, monkeypatch, {"total": "4000.00", "due_date": "2026-10-14"})

    _, result = run(evaluate, tmp_path / "first")
    run(evaluate, tmp_path / "second")

    assert result["kinds"]["invoice"]["lines"]["silent_values"]["count"] == 2
    first = (tmp_path / "first" / "result.json").read_bytes()
    assert first == (tmp_path / "second" / "result.json").read_bytes()


@pytest.mark.parametrize(
    ("before", "after", "check"),
    [
        # Still a fail, for another line, but one objection is gone
        (["total_differs", "negative_value"], ["negative_value"], "K3"),
        # One of two objections with the same reason is gone
        (["negative_value", "negative_value"], ["negative_value"], "K3"),
        # Another objection appears and the old one is gone
        (["data_missing"], ["total_differs"], "K3"),
        # Nothing is gone
        (["negative_value"], ["negative_value", "total_differs"], "none"),
    ],
)
def test_a_check_stops_a_value_when_the_correction_removes_an_objection(
    evaluate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    before: list[str],
    after: list[str],
    check: str,
) -> None:
    def output(reasons: list[str]) -> SimpleNamespace:
        findings = [SimpleNamespace(reason=reason) for reason in reasons]
        return SimpleNamespace(result=CheckOutcome.fail, findings=findings)

    reading, _, _ = evaluate.measure_reading.read("inv-02")
    monkeypatch.setattr(evaluate.route, "run", lambda *_: {Rule.K3: output(after)})

    found = evaluate.route.stopped_by(
        "inv-02", reading, {Rule.K3: output(before)}, "total", ("3270.00", 1)
    )

    assert found == check


def test_a_document_gone_from_both_folders_is_named(
    evaluate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    folder = take(evaluate, monkeypatch, tmp_path, *ALL)
    (folder / "pdf" / "inv-07.pdf").unlink()
    (folder / "truth" / "inv-07.json").unlink()

    code, result = run(evaluate, tmp_path / "out")

    assert code == 1
    problem = (
        "29 documents, the pass lines say 30"
        " (missing: inv-07; not in arrival.json: none)"
    )
    assert result["problems"] == {"invoice": [problem]}
    assert f"problem invoice: {problem}\n" in capsys.readouterr().out
    lines = result["kinds"]["invoice"]["lines"]
    assert "met" not in [line["status"] for line in lines.values()]
    assert result["lines"][FAULTY]["status"] == "missed"
    assert result["lines"][GOOD]["status"] == "missed"


def test_a_document_that_did_not_arrive_is_named(
    evaluate: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    folder = take(evaluate, monkeypatch, tmp_path, "inv-01")
    (folder / "pdf" / "inv-01.pdf").rename(folder / "pdf" / "inv-99.pdf")
    (folder / "truth" / "inv-01.json").rename(folder / "truth" / "inv-99.json")

    code, result = run(evaluate, tmp_path / "out")

    assert code == 1
    assert result["problems"]["invoice"][0].endswith("not in arrival.json: inv-99)")


def test_a_damaged_truth_file_leaves_no_line_met(
    evaluate: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    folder = take(evaluate, monkeypatch, tmp_path, "inv-01", "inv-02", "inv-05")
    # With no truth, inv-05 adds nothing to the count of all fields
    (folder / "truth" / "inv-05.json").write_bytes(b"{")

    code, result = run(evaluate, tmp_path / "out")

    assert code == 1
    assert result["kinds"]["invoice"]["lines"]["all_fields"]["status"] == "missed"
    # Whether it is faulty is not known, so it is in neither count
    assert scored(result, FAULTY) == ("missed", 1, 1, {})
    assert scored(result, GOOD) == ("missed", 1, 1, {})


def test_a_kind_missing_from_the_pass_lines_is_named(
    evaluate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    take(evaluate, monkeypatch, tmp_path, "inv-01")
    change_pass_lines(
        evaluate, monkeypatch, tmp_path, lambda lines: lines["kinds"].pop("invoice")
    )

    code, result = run(evaluate, tmp_path / "out")

    assert code == 1
    assert result["problems"] == {"invoice": ["not in the pass lines"]}
    assert "problem invoice: not in the pass lines\n" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("kind", "name", "key"),
    [
        ("invoice", "check_fields", "exactly"),  # not a mark
        ("invoice", "check_fields", "at_least_precent"),  # would leave no mark
        ("contract", "critical_fields", "mesured"),  # written for measured
    ],
)
def test_a_key_that_is_not_known_is_named(
    evaluate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    kind: str,
    name: str,
    key: str,
) -> None:
    def add(pass_lines: dict[str, Any]) -> None:
        line = pass_lines["kinds"][kind]["lines"][name]
        if key == "mesured":
            del line["measured"]
        line[key] = 1

    take(evaluate, monkeypatch, tmp_path, "inv-01")
    change_pass_lines(evaluate, monkeypatch, tmp_path, add)

    code, result = run(evaluate, tmp_path / "out")

    assert code == 1
    line = result["kinds"][kind]["lines"][name]
    assert line == {"status": "missed", "unknown_keys": [key]}
    printed = capsys.readouterr().out
    assert f"{kind} {name}: missed, unknown keys: {key}\n" in printed


@pytest.mark.parametrize(
    ("line", "right", "of", "status"),
    [
        ({"at_least_percent": 95}, 95, 100, "met"),
        ({"at_least_percent": 95}, 94, 100, "missed"),
        ({"at_least": 29, "of": 32}, 29, 32, "met"),
        ({"at_least": 29, "of": 32}, 28, 32, "missed"),
        ({"at_least": 29, "of": 32}, 29, 31, "missed"),  # too few counted
        ({"at_most": 0}, 20, 20, "met"),
        ({"at_most": 0}, 19, 20, "missed"),
        ({"at_most_percent": 20}, 8, 10, "met"),
        ({"at_most_percent": 20}, 7, 10, "missed"),
        ({}, 1, 2, "published"),
        ({}, 0, 0, "missed"),
    ],
)
def test_the_marks_of_a_line(
    evaluate: ModuleType,
    line: dict[str, int],
    right: int,
    of: int,
    status: str,
) -> None:
    assert evaluate.status_of(line, right, of) == status


def again(
    command: ModuleType, out: Path, capsys: pytest.CaptureFixture[str]
) -> tuple[int, str]:
    """Runs the command and gives only what this run printed."""
    capsys.readouterr()
    code = command.main(["--out", str(out / "again")])
    return code, capsys.readouterr().out


def accept(command: ModuleType, out: Path) -> None:
    """Accepts the result of a run as a person does: by copying its file."""
    command.main(["--out", str(out / "first")])
    shutil.copy(out / "first" / "result.json", command.ACCEPTED)


def test_the_accepted_result_passes(
    gate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    take(gate, monkeypatch, tmp_path, *FIVE)
    accept(gate, tmp_path)

    code, printed = again(gate, tmp_path, capsys)

    assert code == 0
    assert NOT_ACCEPTED not in printed


def test_with_no_accepted_file_the_run_fails_and_writes_none(
    gate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    take(gate, monkeypatch, tmp_path, *FIVE)

    code, printed = again(gate, tmp_path, capsys)

    assert code == 1
    line = "accepted.json is missing or unreadable (FileNotFoundError)"
    assert f"{NOT_ACCEPTED}{line}\n" in printed
    assert "copy evals/out/result.json to evals/accepted.json" in printed
    assert not gate.ACCEPTED.exists()


def write_as_the_command(path: Path, result: dict[str, Any]) -> None:
    text = json.dumps(result, sort_keys=True, indent=2, ensure_ascii=False)
    path.write_bytes(f"{text}\n".encode())


def rewrite(path: Path, change: int) -> None:
    """Changes a number of an accepted result, keeping how the command writes it."""
    result = json.loads(path.read_bytes())
    result["kinds"]["invoice"]["lines"]["critical_fields"]["right"] += change
    write_as_the_command(path, result)


def drop(path: Path, part: str) -> None:
    """Takes a fingerprint out of an accepted result."""
    result = json.loads(path.read_bytes())
    del result["fingerprints"][part]
    write_as_the_command(path, result)


def reformat(path: Path) -> None:
    path.write_bytes(json.dumps(json.loads(path.read_bytes())).encode())


RIGHT = "kinds.invoice.lines.critical_fields.right: "


@pytest.mark.parametrize(
    ("edit", "line"),
    [
        (lambda path: rewrite(path, 1), RIGHT),  # a number made better
        (lambda path: rewrite(path, -1), RIGHT),  # so the new one is better
        (reformat, "accepted.json is not byte for byte what the command writes"),
        (
            lambda path: path.write_bytes(b"{"),
            "accepted.json is missing or unreadable (JSONDecodeError)",
        ),
        # Not compared, but it has to be there
        (
            lambda path: drop(path, "reading_code"),
            "fingerprints.reading_code: missing -> ",
        ),
        (
            lambda path: drop(path, "check_code"),
            "fingerprints.check_code: missing -> ",
        ),
    ],
)
def test_an_accepted_file_edited_by_hand_fails(
    gate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    edit: Callable[[Path], object],
    line: str,
) -> None:
    take(gate, monkeypatch, tmp_path, *FIVE)
    accept(gate, tmp_path)
    edit(gate.ACCEPTED)
    edited = gate.ACCEPTED.read_bytes()

    code, printed = again(gate, tmp_path, capsys)

    assert code == 1
    assert f"{NOT_ACCEPTED}{line}" in printed
    assert gate.ACCEPTED.read_bytes() == edited  # the command never writes it


@pytest.mark.parametrize(
    ("change", "part"),
    [
        (
            lambda patch: patch.setattr(
                answer, "QUESTION", answer.QUESTION.replace("fields", "values")
            ),
            "prompts",
        ),
        (lambda patch: patch.setitem(answer.OPTIONS, "seed", 43), "model"),
    ],
)
def test_another_prompt_or_model_option_is_named(
    gate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    change: Callable[[pytest.MonkeyPatch], object],
    part: str,
) -> None:
    take(gate, monkeypatch, tmp_path, *FIVE)
    accept(gate, tmp_path)
    change(monkeypatch)

    code, printed = again(gate, tmp_path, capsys)

    assert code == 1
    assert f"{NOT_ACCEPTED}fingerprints.{part}: " in printed


def copy_repository(
    command: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Path:
    """Takes the fingerprints of the code and the policies from a copy of them."""
    repository = tmp_path / "repository"
    for folder in ("backend/app", "docs/policies"):
        shutil.copytree(ROOT / folder, repository / folder)
    monkeypatch.setattr(command, "ROOT", repository)
    return repository


def add_a_line(path: Path) -> None:
    with path.open("ab") as file:
        file.write(b"\n")


@pytest.mark.parametrize("name", ["POL-01.md", "POL-99.md"])  # the second is new
def test_a_changed_file_is_named_by_its_part(
    gate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    name: str,
) -> None:
    repository = copy_repository(gate, monkeypatch, tmp_path)
    take(gate, monkeypatch, tmp_path, *FIVE)
    accept(gate, tmp_path)
    add_a_line(repository / "docs" / "policies" / name)

    code, printed = again(gate, tmp_path, capsys)

    assert code == 1
    assert f"{NOT_ACCEPTED}fingerprints.policy_text: " in printed
    assert printed.count(NOT_ACCEPTED) == 1


@pytest.mark.parametrize(
    ("path", "part"),
    [
        ("backend/app/reading/values.py", "reading_code"),
        ("backend/app/truth.py", "reading_code"),
        ("backend/app/checks/k3.py", "check_code"),
        ("backend/app/statuses.py", "check_code"),
    ],
)
def test_a_change_of_code_that_moves_no_number_passes(
    gate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    path: str,
    part: str,
) -> None:
    repository = copy_repository(gate, monkeypatch, tmp_path)
    take(gate, monkeypatch, tmp_path, *FIVE)
    accept(gate, tmp_path)
    add_a_line(repository / path)

    code, printed = again(gate, tmp_path, capsys)

    assert code == 0
    assert NOT_ACCEPTED not in printed
    # The result still says which code it comes from
    result = json.loads((tmp_path / "again" / "result.json").read_bytes())
    accepted = json.loads(gate.ACCEPTED.read_bytes())
    assert result["fingerprints"][part] != accepted["fingerprints"][part]


def test_a_number_is_named_without_the_code_that_changed(
    gate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repository = copy_repository(gate, monkeypatch, tmp_path)
    take(gate, monkeypatch, tmp_path, *FIVE)
    accept(gate, tmp_path)
    add_a_line(repository / "backend" / "app" / "reading" / "values.py")
    add_a_line(repository / "backend" / "app" / "checks" / "k3.py")
    rewrite(gate.ACCEPTED, 1)

    code, printed = again(gate, tmp_path, capsys)

    assert code == 1
    assert f"{NOT_ACCEPTED}{RIGHT}" in printed
    assert printed.count(NOT_ACCEPTED) == 1
    assert "fingerprints." not in printed


def test_exchanged_and_copied_documents_are_named(
    gate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    pdf = take(gate, monkeypatch, tmp_path, *FIVE) / "pdf"
    accept(gate, tmp_path)
    first = (pdf / "inv-01.pdf").read_bytes()
    shutil.copy(pdf / "inv-02.pdf", pdf / "inv-01.pdf")
    (pdf / "inv-02.pdf").write_bytes(first)
    shutil.copy(pdf / "inv-04.pdf", pdf / "inv-05.pdf")

    code, printed = again(gate, tmp_path, capsys)

    assert code == 1
    for name in ("inv-01", "inv-02", "inv-05"):
        assert f"{NOT_ACCEPTED}fingerprints.documents.invoices/{name}: " in printed
    for name in ("inv-04", "inv-06"):
        assert f"fingerprints.documents.invoices/{name}: " not in printed


def test_a_changed_file_of_another_folder_is_named(
    gate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    data = tmp_path / "data"
    for folder in ("reference", "contracts", "delivery_sheets"):
        shutil.copytree(ROOT / "data" / folder, data / folder)
    take(gate, monkeypatch, tmp_path, *FIVE)
    monkeypatch.setattr(gate.measure_reading, "DATA", data)
    accept(gate, tmp_path)
    changed = {
        "contracts/truth/ct-01.json": "contracts/ct-01",
        "delivery_sheets/xlsx/ent-01.xlsx": "delivery_sheets/ent-01",
        "reference/suppliers.json": "reference/suppliers.json",
    }
    for path in changed:
        with (data / path).open("ab") as file:
            file.write(b"\n")

    code, printed = again(gate, tmp_path, capsys)

    assert code == 1
    for key in changed.values():
        assert f"{NOT_ACCEPTED}fingerprints.documents.{key}: " in printed
    assert printed.count(NOT_ACCEPTED) == len(changed)


def test_a_faulty_document_sent_on_differs_from_the_accepted_result(
    gate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    folder = take(gate, monkeypatch, tmp_path, *FIVE)
    accept(gate, tmp_path)
    plant(folder, "inv-02", ["price_above_contract"])

    code, printed = again(gate, tmp_path, capsys)

    assert code == 1
    line = f"{NOT_ACCEPTED}lines.{FAULTY}."
    assert f'{line}status: "met" -> "missed"\n' in printed
    miss = 'misses.invoice/inv-02: missing -> ["price_above_contract"]'
    assert f"{line}{miss}\n" in printed


def test_one_wrong_field_fails_although_its_pass_line_is_met(
    gate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    folder = take(gate, monkeypatch, tmp_path, *ALL)
    accept(gate, tmp_path)
    path = folder / "truth" / "inv-01.json"
    truth = json.loads(path.read_bytes())
    truth["fields"]["total"]["value"] = "1.00"
    path.write_bytes(json.dumps(truth).encode())

    code, printed = again(gate, tmp_path, capsys)

    assert code == 1
    assert "invoice critical_fields: met 177/180\n" in printed
    assert f"{NOT_ACCEPTED}{RIGHT}178 -> 177\n" in printed
    line = f"{NOT_ACCEPTED}kinds.invoice.lines.critical_fields.misses.inv-01: "
    assert f'{line}missing -> ["total"]\n' in printed


@pytest.mark.parametrize(
    ("name", "mark"),
    [
        ("silent_values", "at_most"),
        ("silent_values", "of"),
        ("seconds", "at_most"),
        ("seconds", "at_least_percent"),
    ],
)
def test_a_mark_on_a_line_that_is_not_compared_misses_it(
    evaluate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    name: str,
    mark: str,
) -> None:
    def add(pass_lines: dict[str, Any]) -> None:
        pass_lines["kinds"]["invoice"]["lines"][name][mark] = 0

    take(evaluate, monkeypatch, tmp_path, *FIVE)
    change_pass_lines(evaluate, monkeypatch, tmp_path, add)
    misread(evaluate, monkeypatch, {"due_date": "2027-12-31"})

    code, result = run(evaluate, tmp_path / "out")

    assert code == 1
    assert result["kinds"]["invoice"]["lines"][name]["status"] == "missed"
    printed = capsys.readouterr().out.splitlines()
    (line,) = [one for one in printed if one.startswith(f"invoice {name}: ")]
    assert line.startswith(f"invoice {name}: missed ")
    assert line.endswith(f", mark not compared: {mark}")


@pytest.mark.parametrize(
    ("gone", "added", "number", "missing"),
    [
        ("inv-13", None, 29, "inv-13"),  # the count agrees with the pass lines
        (None, "inv-31", 30, "inv-31"),  # only arrival.json names it
    ],
)
def test_a_document_of_arrival_that_is_not_measured_is_named(
    evaluate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    gone: str | None,
    added: str | None,
    number: int,
    missing: str,
) -> None:
    def count(pass_lines: dict[str, Any]) -> None:
        pass_lines["kinds"]["invoice"]["documents"] = number

    folder = take(evaluate, monkeypatch, tmp_path, *ALL)
    change_pass_lines(evaluate, monkeypatch, tmp_path, count)
    if gone:
        (folder / "pdf" / f"{gone}.pdf").unlink()
        (folder / "truth" / f"{gone}.json").unlink()
    if added:
        rows = json.loads(evaluate.ARRIVAL.read_bytes())
        rows.append({"document": f"invoices/{added}"})
        evaluate.ARRIVAL.write_bytes(json.dumps(rows).encode())

    code, _ = run(evaluate, tmp_path / "out")

    assert code == 1
    problem = (
        f"{number} documents, the pass lines say {number}"
        f" (missing: {missing}; not in arrival.json: none)"
    )
    assert f"problem invoice: {problem}\n" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("name", "faults", "route"),
    [
        ("inv-01", [], "waiting_review"),
        ("inv-02", ["price_above_contract"], "waiting_approval"),
    ],
)
def test_faults_that_disagree_with_the_route_are_a_problem(
    evaluate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    name: str,
    faults: list[str],
    route: str,
) -> None:
    folder = take(evaluate, monkeypatch, tmp_path, *FIVE)
    path = folder / "truth" / f"{name}.json"
    truth = json.loads(path.read_bytes())
    truth["planted_faults"] = faults  # the route and the checks stay as they are
    path.write_bytes(json.dumps(truth).encode())

    code, _ = run(evaluate, tmp_path / "out")

    assert code == 1
    problem = f"planted_faults is {faults} but expected_route is {route}"
    assert f"problem invoice/{name}: {problem}\n" in capsys.readouterr().out
