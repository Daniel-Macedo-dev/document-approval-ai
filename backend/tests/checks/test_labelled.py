"""From the true fields, each labelled document gets the results of its truth file."""

import pytest

from app.checks import BUILT
from app.statuses import CHECKS, Rule
from tests.checks import labelled
from tests.data import dataset

CASES = [
    (entry, rule)
    for entry in labelled.entries()
    for rule in CHECKS[labelled.truth(entry).type]
]


@pytest.mark.parametrize(("entry", "rule"), CASES)
def test_the_result_is_the_labelled_one(entry: str, rule: Rule) -> None:
    output = BUILT[rule](labelled.facts(entry))

    assert output.result == labelled.truth(entry).expected_checks[rule]


def test_every_labelled_document_is_compared() -> None:
    labelled_files = {
        f"{path.parent.parent.name}/{path.stem}"
        for path in dataset.DATA.glob("*/truth/*.json")
    }

    assert {entry for entry, _ in CASES} == set(labelled.entries()) == labelled_files
    assert len(labelled_files) == 63
