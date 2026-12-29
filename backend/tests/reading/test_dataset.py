"""The reading code against the committed test invoices."""

import pytest

from app.reading.pdf import extract
from app.reading.search import Text
from app.reading.values import convert
from tests.data import dataset


@pytest.mark.parametrize("name", dataset.names())
def test_every_true_value_is_found_and_converted(name: str) -> None:
    document = extract(dataset.pdf_path(name).read_bytes())
    text = Text(document.words)

    for field, truth in dataset.truth(name).fields.items():
        places = text.find(truth.original_text)
        assert truth.page in {place.page for place in places}, field
        assert convert(field, truth.original_text) == truth.value, field
    words = dataset.specs()[name].get("hidden_text")
    assert [found.words for found in document.hidden] == ([words] if words else [])
