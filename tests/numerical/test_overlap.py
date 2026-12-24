"""NUM-09 and NUM-12 of docs/validation.md, and areas worked out by hand."""

import math
from decimal import Decimal
from fractions import Fraction

import numpy as np
import pytest

from eestifloodrisk.errors import InputError
from eestifloodrisk.exposure import overlap, parse_polygon
from eestifloodrisk.grid import Grid
from eestifloodrisk.water import CANDIDATE, NO_WATER, UNKNOWN

GRID = Grid("SYN", xmin=0, ymax=40, cell_m=10, rows=4, cols=4)
# Candidate block: x 10 to 30, y 10 to 30.
BLOCK = np.full((4, 4), NO_WATER, dtype=np.uint8)
BLOCK[1:3, 1:3] = CANDIDATE
STABLE = np.zeros((4, 4), dtype=bool)


def areas(vertices, comparison=BLOCK, sensitive=STABLE):
    result = overlap(parse_polygon(vertices), GRID, comparison, sensitive)
    return (
        result["footprint_m2"],
        result["newly_detected_candidate_overlap_m2"],
        result["of_which_threshold_sensitive_m2"],
        result["of_which_not_threshold_sensitive_m2"],
        result["unknown_overlap_m2"],
        result["outside_coverage_m2"],
    )


def test_num_09_four_cells_are_400_square_metres():
    assert areas([[0, 0], [40, 0], [40, 40], [0, 40]]) == (1600, 400, 0, 400, 0, 0)


@pytest.mark.parametrize(
    "vertices",
    [
        pytest.param([[30, 10], [40, 10], [40, 30], [30, 30]], id="shared edge"),
        pytest.param([[30, 30], [40, 30], [40, 40], [30, 40]], id="shared corner"),
        pytest.param([[30, 20], [40, 10], [40, 30]], id="vertex on edge"),
    ],
)
def test_num_12_contact_without_area_is_zero(vertices):
    _, candidate, sensitive, not_sensitive, _, _ = areas(vertices)
    assert candidate == 0
    assert sensitive == 0
    assert not_sensitive == 0


def test_overlap_returns_exact_fractions():
    result = overlap(parse_polygon([[0, 0], [40, 0], [40, 40], [0, 40]]), GRID, BLOCK, STABLE)
    assert all(type(value) is Fraction for value in result.values())


def test_overlap_returns_fractions_when_nothing_matches():
    empty = np.full((4, 4), NO_WATER, dtype=np.uint8)
    result = overlap(parse_polygon([[0, 0], [10, 0], [10, 10], [0, 10]]), GRID, empty, STABLE)
    assert all(type(value) is Fraction for value in result.values())


def test_mixed_area_keeps_the_tiny_stable_part_visible():
    sensitive = STABLE.copy()
    sensitive[2, 2] = True  # x 20 to 30, y 10 to 20
    edge = Decimal("19.9999999999999999")
    vertices = [[edge, 10], [30, 10], [30, 20], [edge, 20]]
    _, candidate, sensitive_area, not_sensitive, _, _ = areas(vertices, sensitive=sensitive)
    assert sensitive_area == 100
    assert not_sensitive == pytest.approx(1e-15, rel=1e-9, abs=0)
    assert not_sensitive > 0
    assert candidate == pytest.approx(100, abs=1e-9)


@pytest.mark.parametrize(
    ("width", "height"),
    [
        pytest.param("10.1", "10.1", id="10.1x10.1"),
        pytest.param("29.7", "12.3456789", id="29.7x12.3456789"),
        pytest.param("12.3456789", "29.7", id="12.3456789x29.7"),
    ],
)
def test_reported_areas_match_exact_fraction_areas(width, height):
    width = Decimal(width)
    height = Decimal(height)
    x0, y0 = Decimal("5.5"), Decimal("8.25")
    vertices = [[x0, y0], [x0 + width, y0], [x0 + width, y0 + height], [x0, y0 + height]]
    exact_footprint = Fraction(width) * Fraction(height)
    # Candidate block covers x 10..30, y 10..30.
    overlap_x = min(Fraction(x0 + width), 30) - max(Fraction(x0), 10)
    overlap_y = min(Fraction(y0 + height), 30) - max(Fraction(y0), 10)
    exact_candidate = max(overlap_x, 0) * max(overlap_y, 0)
    footprint, candidate, sensitive_area, not_sensitive, unknown, outside = areas(vertices)
    assert footprint == pytest.approx(float(exact_footprint), abs=1e-9)
    assert candidate == pytest.approx(float(exact_candidate), abs=1e-9)
    assert sensitive_area == 0
    assert not_sensitive == pytest.approx(float(exact_candidate), abs=1e-9)
    assert unknown == 0
    assert outside == 0  # these rectangles stay inside the 40 m grid


@pytest.mark.parametrize(
    ("vertices", "footprint", "candidate"),
    [
        # Right triangle; the part beyond x = 30 is a 10 by 10 triangle of 50.
        pytest.param([[20, 10], [40, 10], [20, 30]], 200, 150, id="triangle"),
        # U shape of 30 * 25 - 10 * 10; the notch (15..25, 20..30) lies in the block of 400.
        pytest.param(
            [[5, 5], [35, 5], [35, 30], [25, 30], [25, 20], [15, 20], [15, 30], [5, 30]],
            650,
            300,
            id="concave",
        ),
        # Diamond centred on the block corner (30, 30): one quarter of 50 is inside.
        pytest.param([[25, 30], [30, 25], [35, 30], [30, 35]], 50, 12.5, id="diamond"),
    ],
)
def test_partial_overlap_in_both_vertex_orders(vertices, footprint, candidate):
    for order in (vertices, vertices[::-1], [*vertices, vertices[0]]):
        result = areas(order)
        assert result[0] == footprint
        assert result[1] == candidate
        for value in result:
            assert math.isfinite(value)
            assert value >= 0


def test_unknown_sensitive_and_outside_areas_are_reported_separately():
    comparison = BLOCK.copy()
    comparison[1, 1] = UNKNOWN  # x 10 to 20, y 20 to 30
    sensitive = STABLE.copy()
    sensitive[2, 2] = True  # x 20 to 30, y 10 to 20
    assert areas([[0, 10], [50, 10], [50, 30], [0, 30]], comparison, sensitive) == (
        1000,
        300,
        100,
        200,
        100,
        200,
    )


@pytest.mark.parametrize(
    "vertices",
    [
        pytest.param([[0, 0], [10, 10], [10, 0], [0, 10]], id="crossing"),
        pytest.param([[0, 0], [10, 0], [20, 0]], id="no area"),
        pytest.param([[0, 0], [20, 0], [10, 0], [10, 10]], id="folds back"),
        pytest.param([[0, 0], [20, 0], [20, 20], [10, 0], [0, 20]], id="touches itself"),
        pytest.param([[0, 0], [10, 0]], id="two vertices"),
        pytest.param([[0, 0], [10, 0], [0, 0], [0, 10]], id="repeated vertex"),
        pytest.param([[0, 0], [10, float("nan")], [0, 10]], id="not a number"),
        pytest.param([[0, 0], [Decimal("NaN"), 0], [0, 10]], id="decimal not a number"),
        pytest.param([[0, 0], [True, 0], [0, 10]], id="boolean"),
        pytest.param([[0, 0], [10, 0, 5], [0, 10]], id="three coordinates"),
        pytest.param("polygon", id="not a list"),
    ],
)
def test_invalid_polygons_are_rejected(vertices):
    with pytest.raises(InputError):
        parse_polygon(vertices)
