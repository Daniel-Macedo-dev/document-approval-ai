import importlib.util
import json
import shutil
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from app.core.config import settings
from app.reading import Reading, recordings
from app.statuses import DocumentType

ROOT = Path(__file__).parents[3]


@pytest.fixture
def evaluate(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(ROOT / "evals"))
    monkeypatch.setattr(settings, "MODEL_MODE", "recorded")
    monkeypatch.setattr(recordings, "DIRECTORY", ROOT / "data" / "recordings")
    path = ROOT / "evals" / "evaluate.py"
    spec = importlib.util.spec_from_file_location("evaluate", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def take(
    evaluate: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *names: str,
) -> Path:
    """Makes copies of some invoices the whole set."""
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

    run(evaluate, tmp_path / "first")
    run(evaluate, tmp_path / "second")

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
    take(evaluate, monkeypatch, tmp_path, "inv-01")
    monkeypatch.setattr(recordings, "DIRECTORY", tmp_path / "no-recordings")

    code, result = run(evaluate, tmp_path / "out")

    assert code == 1
    assert result["problems"] == {"invoice/inv-01": ["no recorded answer"]}
    assert result["kinds"]["invoice"]["lines"]["critical_fields"]["right"] == 0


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
    assert "invoice silent_values: published 0\n" in printed
    assert "invoice seconds: published median " in printed
    assert len(result["documents"]["invoice"]) == 30
    invoice = result["kinds"]["invoice"]["lines"]
    assert invoice["critical_fields"]["status"] == "met"
    assert invoice["all_fields"]["status"] == "met"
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
