"""NUM-09 and NUM-12 of docs/validation.md, and areas worked out by hand."""

from decimal import Decimal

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
    return tuple(result.values())  # footprint, candidate, sensitive, unknown, outside


def test_num_09_four_cells_are_400_square_metres():
    assert areas([[0, 0], [40, 0], [40, 40], [0, 40]]) == (1600, 400, 0, 0, 0)


@pytest.mark.parametrize(
    "vertices",
    [
        pytest.param([[30, 10], [40, 10], [40, 30], [30, 30]], id="shared edge"),
        pytest.param([[30, 30], [40, 30], [40, 40], [30, 40]], id="shared corner"),
        pytest.param([[30, 20], [40, 10], [40, 30]], id="vertex on edge"),
    ],
)
def test_num_12_contact_without_area_is_zero(vertices):
    assert areas(vertices)[1] == 0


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


def test_unknown_sensitive_and_outside_areas_are_reported_separately():
    comparison = BLOCK.copy()
    comparison[1, 1] = UNKNOWN  # x 10 to 20, y 20 to 30
    sensitive = STABLE.copy()
    sensitive[2, 2] = True  # x 20 to 30, y 10 to 20
    assert areas([[0, 10], [50, 10], [50, 30], [0, 30]], comparison, sensitive) == (
        1000,
        300,
        100,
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
