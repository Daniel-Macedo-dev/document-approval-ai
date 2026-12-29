"""The generator refuses a spec whose truth file would not match the page."""

import json
import shutil
from importlib import import_module
from pathlib import Path

import pytest

from tests.data import dataset

LAYOUTS = ("danfe", "vale", "serra", "quimica", "embalagens", "eletrica", "pedra")
EXTRAS = ("freight", "other_charges", "taxes", "discount")
# A DANFE prints all four; of the other layouts only quimica prints one
NOT_PRINTED = [
    (layout, extra)
    for layout in LAYOUTS
    for extra in EXTRAS
    if layout != "danfe" and (layout, extra) != ("quimica", "discount")
]


@pytest.mark.parametrize(("layout", "extra"), NOT_PRINTED)
def test_a_value_the_layout_does_not_print_is_refused(
    monkeypatch: pytest.MonkeyPatch, layout: str, extra: str
) -> None:
    monkeypatch.syspath_prepend(str(dataset.DATA))
    invoices = import_module("generator.types.invoices")
    # 400.00 also stands elsewhere on a page, so finding the text proves nothing
    spec = dataset.specs()["inv-03"] | {"layout": layout, extra: "400.00"}
    party = {"name": "Exemplo", "cnpj": dataset.BUYER}

    with pytest.raises(SystemExit, match=f"inv-03: .*{extra}"):
        invoices.values_of(spec, [], {"supplier": party, "recipient": party})


def test_a_value_on_a_copy_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.syspath_prepend(str(dataset.DATA))
    invoices = import_module("generator.types.invoices")
    ignored = {"freight": "180.00", "number": "1", "lines": [["CX-30", "1", "3.65"]]}
    spec = dataset.specs()["inv-15"] | ignored
    # The source of the copy is there, so only the refusal can stop the generator
    for part, suffix in (("pdf", "pdf"), ("truth", "json")):
        source = Path("invoices", part, f"{spec['copy_of']}.{suffix}")
        (tmp_path / source).parent.mkdir(parents=True)
        shutil.copyfile(dataset.DATA / source, tmp_path / source)
    (tmp_path / "invoices" / "specs.json").write_text(json.dumps([spec]), "utf-8")
    monkeypatch.setattr(invoices.common, "DATA", tmp_path)

    with pytest.raises(SystemExit, match="inv-15: .*freight, lines, number"):
        invoices.generate(tmp_path, {})
