"""The pilot square and its 2 m edge zone, with distances worked out by hand."""

import math
import subprocess
import sys
from decimal import Decimal

import pytest

from eestifloodrisk.errors import InputError
from eestifloodrisk.pilot import pilot_coverage

MIDDLE_EAST, MIDDLE_NORTH = 659440, 6474300
# Written as text, because Decimal arithmetic would round to 28 digits before the call.
JUST_OVER = "." + "0" * 40 + "1"
JUST_UNDER = "." + "9" * 40


@pytest.mark.parametrize(
    ("easting", "northing", "expected"),
    [
        (MIDDLE_EAST, MIDDLE_NORTH, (True, False)),
        # West and south edges belong to the square, east and north edges do not.
        (658440, MIDDLE_NORTH, (True, True)),
        (MIDDLE_EAST, 6473300, (True, True)),
        (660440, MIDDLE_NORTH, (False, True)),
        (MIDDLE_EAST, 6475300, (False, True)),
        (658440, 6473300, (True, True)),
        (660440, 6475300, (False, True)),
        (658440, 6475300, (False, True)),
        (660440, 6473300, (False, True)),
        # Exactly 2 m from an edge counts as near.
        (658442, MIDDLE_NORTH, (True, True)),
        (660438, MIDDLE_NORTH, (True, True)),
        (MIDDLE_EAST, 6473302, (True, True)),
        (MIDDLE_EAST, 6475298, (True, True)),
        (658438, MIDDLE_NORTH, (False, True)),
        (660442, MIDDLE_NORTH, (False, True)),
        (MIDDLE_EAST, 6473298, (False, True)),
        (MIDDLE_EAST, 6475302, (False, True)),
        # On the line of an edge, but beyond its end.
        (658440, 6475303, (False, False)),
        (660443, 6473300, (False, False)),
        # The coordinates in the wrong order.
        (MIDDLE_NORTH, MIDDLE_EAST, (False, False)),
        (0, 0, (False, False)),
        (-MIDDLE_EAST, -MIDDLE_NORTH, (False, False)),
    ],
)
@pytest.mark.parametrize("kind", [int, float, Decimal])
def test_square_and_edge_zone(easting, northing, expected, kind):
    result = pilot_coverage(kind(easting), kind(northing))
    assert result == expected
    assert [type(part) for part in result] == [bool, bool]


@pytest.mark.parametrize(("corner_east", "west_or_east"), [(658440, -1), (660440, 1)])
@pytest.mark.parametrize(("corner_north", "south_or_north"), [(6473300, -1), (6475300, 1)])
def test_outside_a_corner_the_distance_is_to_the_corner_point(
    corner_east, west_or_east, corner_north, south_or_north
):
    def at(east, north):
        return pilot_coverage(
            corner_east + west_or_east * Decimal(east),
            corner_north + south_or_north * Decimal(north),
        )

    assert at("1.2", "1.6") == (False, True)  # exactly 2 m: 1.44 + 2.56 = 4
    assert at("1.2", "1.6000000000000001") == (False, False)
    assert at("1.5", "1.5") == (False, False)  # within 2 m on each axis, 2.12 m away


@pytest.mark.parametrize(
    ("easting", "expected"),
    [
        (Decimal("658437" + JUST_UNDER), (False, False)),
        (Decimal("658438" + JUST_OVER), (False, True)),
        (Decimal("658439" + JUST_UNDER), (False, True)),
        (Decimal("658441" + JUST_UNDER), (True, True)),
        (Decimal("658442" + JUST_OVER), (True, False)),
        (Decimal("660437" + JUST_UNDER), (True, False)),
        (Decimal("660439" + JUST_UNDER), (True, True)),
        (Decimal("660442" + JUST_OVER), (False, False)),
        (math.nextafter(658440, 0), (False, True)),
        (math.nextafter(658442, 1e9), (True, False)),
        (math.nextafter(660440, 0), (True, True)),
        (math.nextafter(660442, 1e9), (False, False)),
    ],
)
def test_nothing_is_rounded(easting, expected):
    assert pilot_coverage(easting, MIDDLE_NORTH) == expected


@pytest.mark.parametrize(
    ("easting", "expected"),
    [("658440", (True, True)), ("659440", (True, False)), ("660440", (False, True))],
)
def test_types_can_be_mixed(easting, expected):
    assert pilot_coverage(Decimal(easting), float(MIDDLE_NORTH)) == expected
    assert pilot_coverage(float(easting), Decimal(MIDDLE_NORTH)) == expected


def test_extreme_finite_numbers_are_ordinary_places_and_answered_promptly():
    # In a process of its own, because a slow calculation could not be interrupted here.
    code = """
from decimal import Decimal
from eestifloodrisk.pilot import pilot_coverage
for text in ("1e999999999", "-1e999999999", "1e-999999999", "-1e-999999999", "0e999999999"):
    assert pilot_coverage(Decimal(text), 6474300) == (False, False)
    assert pilot_coverage(659440, Decimal(text)) == (False, False)
assert pilot_coverage(1e308, 5e-324) == (False, False)
"""
    subprocess.run([sys.executable, "-c", code], check=True, timeout=20)


@pytest.mark.parametrize(
    "bad",
    [
        math.nan,
        math.inf,
        -math.inf,
        Decimal("NaN"),
        Decimal("sNaN"),
        Decimal("-Infinity"),
        10**400,
        -(10**400),
        True,
        False,
        None,
        "659440",
        1j,
    ],
)
def test_values_that_are_not_finite_numbers_are_rejected(bad):
    def message(easting, northing):
        with pytest.raises(InputError) as caught:
            pilot_coverage(easting, northing)
        return str(caught.value)

    easting = "The easting must be a finite number of a plausible size."
    northing = "The northing must be a finite number of a plausible size."
    assert message(bad, MIDDLE_NORTH) == easting
    assert message(MIDDLE_EAST, bad) == northing
    assert message(bad, bad) == easting
    assert message(0, bad) == northing  # also when the easting already settles the answer
