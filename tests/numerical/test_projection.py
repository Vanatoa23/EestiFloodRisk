"""Longitude and latitude to EPSG:3301 and back, against values worked out elsewhere."""

import math
from decimal import Decimal

import pytest

from eestifloodrisk.errors import InputError
from eestifloodrisk.projection import to_geographic, to_projected

# Boundary marks printed in both systems in annex 1 of the Government of Estonia regulation
# "Eesti Vabariigi ja Venemaa Föderatsiooni vahelise ajutise kontrolljoone koordinaadid"
# (RT I, 13.01.2015, 15). A regulation is outside copyright (Copyright Act, section 5(3)).
# Mark, northing, easting, latitude and longitude in degrees, minutes, seconds.
PUBLISHED_MARKS = [
    (17, 6386934.3, 698784.7, (57, 34, 49.70), (27, 19, 25.97)),
    (77, 6394027.6, 702180.8, (57, 38, 33.19), (27, 23, 11.60)),
    (144, 6402504.6, 705397.5, (57, 43, 1.53), (27, 26, 51.48)),
    (204, 6404533.9, 710922.7, (57, 43, 57.73), (27, 32, 31.21)),
    (264, 6410264.6, 707993.9, (57, 47, 7.67), (27, 29, 52.52)),
    (411, 6422992.6, 726399.7, (57, 53, 26.02), (27, 49, 8.38)),
    (489, 6426725.4, 718202.2, (57, 55, 41.30), (27, 41, 4.04)),
    (519, 6436020.4, 715808.2, (58, 0, 45.52), (27, 39, 9.54)),
]
# The annex rounds to 0.01 second (up to 0.155 m north, 0.083 m east) and to 0.1 m.
MARK_TOLERANCE_NORTH_M = 0.21
MARK_TOLERANCE_EAST_M = 0.15

# Calculated once with PROJ 9.8.1, which this project does not otherwise use.
PROJ_POINTS = [
    (24, 58, 500000.0, 6428734.8827),
    (21.8, 58.4, 371391.9484, 6475395.1423),
    (23.5, 58.95, 471222.5628, 6534653.4725),
    (24.75, 59.44, 542555.3572, 6589368.1807),
    (28.2, 59.4, 738438.1137, 6592141.3554),
    (27, 57.55, 679580.3391, 6382630.4492),
    (20, 57, 256970.4285, 6324597.7829),
    (20, 60, 276886.4291, 6658179.5137),
    (29, 57, 803685.6737, 6328673.1233),
    (29, 60, 778798.9737, 6661920.8845),
]


def degrees(parts):
    return parts[0] + parts[1] / 60 + parts[2] / 3600


@pytest.mark.parametrize(("mark", "northing", "easting", "latitude", "longitude"), PUBLISHED_MARKS)
def test_published_boundary_marks(mark, northing, easting, latitude, longitude):
    point = to_projected(degrees(longitude), degrees(latitude))
    assert abs(point.easting - easting) <= MARK_TOLERANCE_EAST_M
    assert abs(point.northing - northing) <= MARK_TOLERANCE_NORTH_M


@pytest.mark.parametrize(("longitude", "latitude", "easting", "northing"), PROJ_POINTS)
def test_agrees_with_proj_within_a_millimetre(longitude, latitude, easting, northing):
    assert to_projected(longitude, latitude) == pytest.approx((easting, northing), abs=1e-3)
    assert to_geographic(easting, northing) == pytest.approx((longitude, latitude), abs=1e-8)


def test_origin_defined_by_regulation():
    # Geodetic system regulation, section 6: 57° 31' 03.19415" N, 24° E is N 6 375 000, E 500 000.
    latitude = degrees((57, 31, 3.19415))
    assert to_projected(24, latitude) == pytest.approx((500000, 6375000), abs=1e-6)


def test_pilot_anchor_in_the_architecture_document():
    longitude, latitude = degrees((26, 43, 34.251)), degrees((58, 22, 48.079))
    assert to_projected(longitude, latitude) == pytest.approx((659442.75, 6474301.30), abs=0.01)


def test_results_name_their_axes():
    point = to_projected(24.75, 59.44)
    assert point == (point.easting, point.northing)
    place = to_geographic(point.easting, point.northing)
    assert place == (place.longitude, place.latitude)


def test_east_and_west_of_the_central_meridian_mirror_each_other():
    west, east = to_projected(22, 58.5), to_projected(26, 58.5)
    assert 500000 - west.easting == pytest.approx(east.easting - 500000, abs=1e-6)
    assert west.northing == pytest.approx(east.northing, abs=1e-6)


def test_round_trip_over_the_whole_accepted_area():
    for longitude in [20 + step / 4 for step in range(37)]:
        for latitude in [57 + step / 8 for step in range(25)]:
            point = to_projected(longitude, latitude)
            place = to_geographic(*point)
            again = to_projected(
                min(max(place.longitude, 20), 29), min(max(place.latitude, 57), 60)
            )
            assert math.dist(point, again) < 0.001
            assert place == pytest.approx((longitude, latitude), abs=1e-9)


def test_exact_decimal_input_gives_the_same_result():
    assert to_projected(Decimal("26.75"), Decimal("58.375")) == to_projected(26.75, 58.375)


@pytest.mark.parametrize(
    ("longitude", "latitude"), [(58.38, 26.72), (59.99, 20), (57, 29), (60, 28.9)]
)
def test_swapped_longitude_and_latitude_are_rejected(longitude, latitude):
    with pytest.raises(InputError, match="longitude first"):
        to_projected(longitude, latitude)


@pytest.mark.parametrize(
    ("easting", "northing"), [(6474301.3, 659442.75), (6324597.8, 256970.4), (6661920.9, 778799)]
)
def test_swapped_easting_and_northing_are_rejected(easting, northing):
    with pytest.raises(InputError, match="easting first"):
        to_geographic(easting, northing)


@pytest.mark.parametrize(
    ("longitude", "latitude"),
    [
        (math.nextafter(20, 0), 58),
        (math.nextafter(29, 99), 58),
        (24, math.nextafter(57, 0)),
        (24, math.nextafter(60, 99)),
        (Decimal("29.00000000000000000000000001"), 58),
        (0, 0),
        (-26.7, 58.4),
        (26.7, -58.4),
        (386.7, 58.4),
    ],
)
def test_places_outside_the_accepted_area_are_rejected(longitude, latitude):
    with pytest.raises(InputError, match="outside"):
        to_projected(longitude, latitude)


@pytest.mark.parametrize(
    ("easting", "northing"),
    [
        (0, 0),
        (500000, 6317000),
        (500000, 6652000),
        (256000, 6324597.8),
        (804000, 6328673.1),
    ],
)
def test_projected_points_outside_the_accepted_area_are_rejected(easting, northing):
    with pytest.raises(InputError, match="outside"):
        to_geographic(easting, northing)


@pytest.mark.parametrize(
    ("convert", "first", "second"),
    [
        (to_projected, 10**400, 58),
        (to_geographic, 500000, 10**400),
        (to_geographic, -(10**400), 6400000),
    ],
)
def test_whole_numbers_too_large_for_a_float_are_rejected(convert, first, second):
    with pytest.raises(InputError, match="finite number"):
        convert(first, second)


@pytest.mark.parametrize("convert", [to_projected, to_geographic])
@pytest.mark.parametrize(
    "bad",
    [
        math.nan,
        math.inf,
        -math.inf,
        Decimal("NaN"),
        Decimal("sNaN"),
        Decimal("Infinity"),
        None,
        "24",
        True,
        1j,
    ],
)
def test_values_that_are_not_finite_numbers_are_rejected(convert, bad):
    good = (24, 58) if convert is to_projected else (500000, 6428734)
    for pair in [(bad, good[1]), (good[0], bad)]:
        with pytest.raises(InputError, match="finite number"):
            convert(*pair)
