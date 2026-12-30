"""The look for totals in a delivery sheet: what it finds, and how long it takes."""

import asyncio
import random
import time
from decimal import Decimal

import openpyxl

from app.reading.header import Cell
from app.reading.sheet import _is_total, _Span, read_sheet
from tests.reading.test_sheet import HEADER, columns, saved

NAMES = [1, 2]
# Few values, so that many numbers are the sum of lines above them
QUANTITIES = [
    None,
    Decimal("0"),
    Decimal("1"),
    Decimal("2"),
    Decimal("-1"),
    Decimal("-2.5"),
    Decimal("0.1"),
    Decimal("0.2"),
    Decimal("0.3"),
    Decimal("1.250"),
]


def added_again(spans: list[list[Decimal | None]], number: Decimal, least: int) -> bool:
    """The reference: every span is added up again for every number."""
    return any(
        len(span) >= least
        and None not in span
        and sum(quantity for quantity in span if quantity is not None) == number
        for span in spans
    )


def test_running_sums_find_the_same_totals_as_adding_each_span_again() -> None:
    rng = random.Random(20261230)
    worded_row = ({3: Cell("Total", "Total")}, 1)
    bare_row = ({3: Cell("7", 7)}, 2)
    found = {True: 0, False: 0}

    for _ in range(3_000):
        above: list[Decimal | None] = []
        since = 0  # in `above`, where the lines after the last total start
        whole, recent = _Span(), _Span()
        for _ in range(rng.randint(1, 30)):
            cells, least = rng.choice([worded_row, bare_row])
            spans = [above, above[since:]]
            if rng.random() < 0.5:  # a sum of one of the spans, or close to it
                chosen = rng.choice(spans)
                number = sum((q for q in chosen if q is not None), Decimal(0))
                number += rng.choice([Decimal(0), Decimal(0), Decimal("0.1")])
            else:
                number = rng.choice([q for q in QUANTITIES if q is not None])
            expected = added_again(spans, number, least)

            assert _is_total(cells, NAMES, number, [whole, recent]) == expected, (
                above,
                since,
                number,
                least,
            )

            found[expected] += 1
            if expected:
                since, recent = len(above), _Span()
            else:
                quantity = rng.choice(QUANTITIES) if rng.random() < 0.3 else number
                above.append(quantity)
                whole.add(quantity)
                recent.add(quantity)

    assert min(found.values()) > 1_000  # both answers were put to the test


def test_twenty_thousand_rows_with_only_a_quantity_are_read_in_seconds() -> None:
    made = openpyxl.Workbook()
    made.worksheets[0].append(HEADER)
    # No number is as large as two of them together: none is a total, so every
    # row is a line and both spans keep growing
    for number in range(20_000):
        made.worksheets[0].append([None, None, 1_000_000 + number])
    content = saved(made)

    start = time.perf_counter()
    reading = asyncio.run(read_sheet(content, columns()))
    elapsed = time.perf_counter() - start

    quantities = [f.value for f in reading.fields if f.name.endswith(".quantity")]
    assert len(quantities) == 20_000
    assert (quantities[0], quantities[-1]) == ("1000000", "1019999")
    assert elapsed < 10, f"read in {elapsed:.1f} s"
