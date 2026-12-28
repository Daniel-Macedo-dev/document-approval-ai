"""The generator refuses a spec whose truth file would not match the page."""

from importlib import import_module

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
