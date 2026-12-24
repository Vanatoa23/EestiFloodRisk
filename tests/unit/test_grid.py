import math

import pytest

from eestifloodrisk.errors import InputError
from eestifloodrisk.grid import Grid

GRID = Grid("SYN", xmin=0, ymax=40, cell_m=10, rows=4, cols=4)


@pytest.mark.parametrize(
    ("x", "y", "cell"),
    [
        (5, 35, (0, 0)),
        (0, 40, (0, 0)),
        (10, 40, (0, 1)),
        (9.999, 30.001, (0, 0)),
        (10, 30, (1, 1)),
        (39.999, 0.001, (3, 3)),
        # Closest representable points on each side of an edge.
        (15, 1e-15, (3, 1)),
        (15, 5e-324, (3, 1)),
        (15, math.nextafter(30, 40), (0, 1)),
        (15, math.nextafter(30, 0), (1, 1)),
        (math.nextafter(10, 0), 35, (0, 0)),
        (math.nextafter(10, 40), 35, (0, 1)),
        (math.nextafter(40, 0), 35, (0, 3)),
    ],
)
def test_cell_owns_its_west_and_north_edges(x, y, cell):
    assert GRID.cell_at(x, y) == cell


@pytest.mark.parametrize("point", [(40, 20), (20, 0), (-0.001, 20), (20, 40.001), (-5e-324, 20)])
def test_outside_points_are_explained(point):
    with pytest.raises(InputError, match="outside the covered area"):
        GRID.cell_at(*point)


@pytest.mark.parametrize("point", [(float("nan"), 1), (1, float("inf"))])
def test_non_finite_points_are_rejected(point):
    with pytest.raises(InputError, match="finite"):
        GRID.cell_at(*point)


def test_points_beside_an_edge_far_from_zero():
    west = Grid("SYN", xmin=-10, ymax=30, cell_m=10, rows=4, cols=4)
    assert west.cell_at(math.nextafter(30, 0), 25) == (0, 3)


def test_half_cell_origin():
    shifted = Grid("SYN", xmin=5, ymax=45, cell_m=10, rows=4, cols=4)
    assert shifted.cell_at(14.999, 35.001) == (0, 0)
    assert shifted.cell_at(15, 35) == (1, 1)
    assert shifted.cell_bounds(1, 1) == (15, 25, 25, 35)


@pytest.mark.parametrize("change", [{"cell_m": 0}, {"rows": 0}, {"xmin": float("nan")}])
def test_bad_grids_are_rejected(change):
    values = {"crs": "SYN", "xmin": 0, "ymax": 40, "cell_m": 10, "rows": 4, "cols": 4}
    with pytest.raises(InputError):
        Grid(**{**values, **change})
