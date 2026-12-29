import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from app.core.config import settings
from app.reading import recordings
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
    # The page has no freight: the 0,00 of its discount makes it look found
    assert "inv-29 freight: got 0.00 (page 1), expected nothing" in report
    assert "inv-29 discount" not in report
    assert "- inv-29 total\n" in report
    assert (tmp_path / "pass-2" / "inv-29.json").is_file()
    assert not recordings.DIRECTORY.exists()


def test_a_found_value_is_compared_as_a_number_or_a_name(measure: ModuleType) -> None:
    assert measure.same("total", "745.0", "745.00")
    assert measure.same("lines.1.quantity", "10", "10.000")
    assert measure.same("supplier_name", "exemplo  ltda.", "Exemplo Ltda.")
    assert not measure.same("number", "812", "000812")
    assert not measure.same("total", "745.01", "745.00")
    assert not measure.same("total", "abc", "745.00")


def test_a_wrong_value_counts_only_when_it_is_shown_as_found(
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


def test_recording_is_refused_without_a_real_model(
    measure: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(settings, "MODEL_MODE", "recorded")

    with pytest.raises(SystemExit):
        measure.main(["--record", "--out", str(tmp_path)])
