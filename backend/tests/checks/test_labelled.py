"""From the true fields, each labelled document gets the results of its truth file."""

import pytest

from app.checks import BUILT
from app.statuses import CHECKS, Rule
from tests.checks import labelled

HERE = (Rule.K1, Rule.K2, Rule.K3, Rule.K4, Rule.K5, Rule.K6, Rule.K7)
CASES = [
    (entry, rule)
    for entry in labelled.entries()
    for rule in CHECKS[labelled.truth(entry).type]
    if rule in HERE
]


@pytest.mark.parametrize(("entry", "rule"), CASES)
def test_the_result_is_the_labelled_one(entry: str, rule: Rule) -> None:
    output = BUILT[rule](labelled.facts(entry))

    assert output.result == labelled.truth(entry).expected_checks[rule]


def test_every_labelled_document_is_compared() -> None:
    assert {entry for entry, _ in CASES} == set(labelled.entries())
    assert len(labelled.entries()) >= 30
