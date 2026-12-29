import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from app.core.config import settings
from app.reading import recordings
from tests.reading import contracts
from tests.reading.conftest import FakeModel

ROOT = Path(__file__).parents[3]


@pytest.fixture
def measure() -> ModuleType:
    path = ROOT / "evals" / "measure_reading.py"
    spec = importlib.util.spec_from_file_location("measure_reading", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def truth_answer() -> dict[str, object]:
    """A right answer for inv-29, which has two due dates."""
    return {
        "number": "2166",
        "supplier_name": "  WRONG  name",
        "supplier_cnpj": "33.444.555/0001-00",
        "recipient_cnpj": None,
        "issue_date": "16/11/2026",
        "due_dates": ["31/12/2026", "15/01/2027"],
        "order_numbers": ["PO-4529"],
        "freight": "0,00",
        "other_charges": None,
        "taxes": None,
        "discount": "0,00",
        "total": "999,00",
        "lines": [
            {
                "item": "DG-05",
                "description": None,
                "quantity": "10",
                "unit_price": "74,50",
                "line_total": "745,00",
            }
        ],
    }


def test_the_report_names_what_is_wrong_and_shows_no_doubt(
    measure: ModuleType, model: FakeModel, tmp_path: Path
) -> None:
    model.reply = truth_answer()

    measure.main(["--docs", "inv-29", "--passes", "2", "--out", str(tmp_path)])

    report = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "qwen3.5:4b" in report
    assert "live" in report
    assert report.count("| inv-29 | done |") == 2
    # The page has no freight, so the 0,00 of its discount is not listed as one
    assert "inv-29 freight" not in report
    assert "inv-29 discount" not in report
    assert "- inv-29 total\n" in report
    # The answer leaves out a description that the page has
    assert (
        "inv-29 lines.1.description: missing,"
        " expected Desengraxante industrial 5 L (page 1)" in report
    )
    assert report.count("Critical fields right: 4/6 (66.7%)") == 2
    assert (tmp_path / "pass-2" / "inv-29.json").is_file()
    assert not recordings.DIRECTORY.exists()


def test_a_failed_reading_lists_no_omission_and_has_nothing_right(
    measure: ModuleType, model: FakeModel, tmp_path: Path
) -> None:
    model.done_reason = "length"

    measure.main(["--docs", "inv-29", "--out", str(tmp_path)])

    report = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "| inv-29 | model_error | the answer was cut |" in report
    assert "Critical fields right: 0/6 (0.0%)" in report
    assert "Wrong values with no sign of doubt:\n\n- none" in report


@pytest.mark.parametrize("got", [{}, {"lines.3.item": ("missing", None, None)}])
def test_a_value_left_out_is_wrong_with_no_doubt(
    measure: ModuleType, got: dict[str, tuple[str, str | None, int | None]]
) -> None:
    score = measure.score(got, {"lines.3.item": ("P-204", 2)})

    assert score.silent == ["lines.3.item: missing, expected P-204 (page 2)"]
    assert score.used == (0, 1)


def test_nothing_is_right_in_a_reading_that_did_not_finish(
    measure: ModuleType,
) -> None:
    score = measure.score({}, {"total": ("745.00", 1)}, done=False)

    assert (score.critical, score.used, score.silent) == ((0, 6), (0, 1), [])


def test_a_found_value_is_compared_as_a_number_or_a_name(measure: ModuleType) -> None:
    assert measure.same("total", "745.0", "745.00")
    assert measure.same("lines.1.quantity", "10", "10.000")
    assert measure.same("supplier_name", "exemplo  ltda.", "Exemplo Ltda.")
    assert not measure.same("number", "812", "000812")
    assert not measure.same("total", "745.01", "745.00")
    assert not measure.same("total", "abc", "745.00")


def test_a_value_shown_in_doubt_is_not_listed_as_wrong(
    measure: ModuleType,
) -> None:
    truth = {"total": ("745.00", 1), "number": ("2166", 1), "due_date": ("x", 1)}
    got = {
        "total": ("found", "999.00", 1),
        "number": ("found", "2166", 2),
        "due_date": ("unclear", "y", None),
        "lines.2.item": ("found", "ZZ", 1),
        "taxes": ("missing", None, None),
    }

    score = measure.score(got, truth)

    assert [line.split(":")[0] for line in score.silent] == [
        "lines.2.item",
        "number",
        "total",
    ]
    assert score.unclear == ["due_date"]
    # Four critical fields are in neither: rightly missing
    assert (score.critical, score.used) == ((4, 6), (0, 4))


def test_no_recorded_invoice_has_a_wrong_value_with_no_doubt(
    measure: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(settings, "MODEL_MODE", "recorded")
    monkeypatch.setattr(recordings, "DIRECTORY", ROOT / "data" / "recordings")

    measure.main(["--out", str(tmp_path)])

    report = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "30 documents" in report
    assert "no recorded answer" not in report
    assert "Wrong values with no sign of doubt:\n\n- none\n" in report


def test_contracts_are_measured_by_the_four_fields_read(
    measure: ModuleType, model: FakeModel, tmp_path: Path
) -> None:
    model.reply = contracts.truth_answer("ct-01") | {"recipient_cnpj": None}

    measure.main(["--type", "contract", "--docs", "ct-01", "--out", str(tmp_path)])

    report = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert report.startswith("# Reading of the contracts\n")
    assert "| ct-01 | done | ok |" in report
    assert "Critical fields right: 3/4 (75.0%)" in report
    assert "Wrong values with no sign of doubt:\n\n- none\n" in report
    assert "Unclear values that should be found:\n\n- ct-01 recipient_cnpj\n" in report


def test_all_contracts_and_no_amendment_are_measured_by_default(
    measure: ModuleType, model: FakeModel, tmp_path: Path
) -> None:
    model.reply = contracts.truth_answer("ct-01")

    measure.main(["--type", "contract", "--out", str(tmp_path)])

    read = sorted(path.stem for path in tmp_path.glob("*.json"))
    assert read == contracts.names()


def test_recording_is_refused_without_a_real_model(
    measure: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(settings, "MODEL_MODE", "recorded")

    with pytest.raises(SystemExit):
        measure.main(["--record", "--out", str(tmp_path)])
