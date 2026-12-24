"""NUM-07 and NUM-08 of docs/validation.md."""

from datetime import date
from decimal import Decimal

import pytest

from eestifloodrisk.errors import InputError
from eestifloodrisk.gauge import Stage, distance_m


def stage(verified):
    return Stage(date(2001, 5, 5), Decimal("243"), "invented", Decimal("29.77"), "SYN", verified)


def test_num_07_synthetic_stage_to_height():
    assert stage(verified=True).absolute_height_m() == Decimal("32.20")


def test_num_08_unverified_zero_is_refused():
    with pytest.raises(InputError, match="not verified"):
        stage(verified=False).absolute_height_m()


def test_distance():
    assert distance_m(*map(Decimal, (3, 4, 0, 0))) == 5


@pytest.mark.parametrize(
    ("x", "expected"),
    [("5.049999999999999999", "0.0"), ("5.05", "0.1"), ("5.050000000000000001", "0.1")],
)
def test_distance_is_rounded_once(x, expected):
    assert distance_m(Decimal(x), Decimal(35), Decimal(5), Decimal(35)) == Decimal(expected)
