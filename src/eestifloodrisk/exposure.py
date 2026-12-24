"""Exact area shared by a building footprint and classified grid cells.

Rational arithmetic keeps edge contact at exactly zero area.
"""

from decimal import Decimal
from fractions import Fraction

import numpy as np

from eestifloodrisk.decimals import MAX_NUMBER
from eestifloodrisk.errors import InputError
from eestifloodrisk.grid import Grid
from eestifloodrisk.water import CANDIDATE, UNKNOWN

Point = tuple[Fraction, Fraction]


def _doubled_area(ring: list[Point]) -> Fraction:
    following = ring[1:] + ring[:1]
    return sum(
        (a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, following, strict=True)), Fraction(0)
    )


def _side(a: Point, b: Point, c: Point) -> int:
    value = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    return (value > 0) - (value < 0)


def _in_box(a: Point, b: Point, p: Point) -> bool:
    return all(min(a[i], b[i]) <= p[i] <= max(a[i], b[i]) for i in (0, 1))


def _segments_meet(a: Point, b: Point, c: Point, d: Point) -> bool:
    sides = _side(a, b, c), _side(a, b, d), _side(c, d, a), _side(c, d, b)
    if sides[0] != sides[1] and sides[2] != sides[3]:
        return True
    return any(
        side == 0 and _in_box(p, q, r)
        for side, p, q, r in zip(sides, (a, a, c, c), (b, b, d, d), (c, d, a, b), strict=True)
    )


def _is_coordinate(value) -> bool:
    if type(value) not in (int, float, Decimal) or value != value:  # only NaN differs from itself
        return False
    return -MAX_NUMBER <= value <= MAX_NUMBER


def parse_polygon(coordinates) -> list[Point]:
    """Validate a single exterior ring without holes. The closing vertex is optional."""
    if not isinstance(coordinates, list):
        raise InputError("Building polygon must be a list of [x, y] vertices.")
    ring: list[Point] = []
    for vertex in coordinates:
        if not (
            isinstance(vertex, list) and len(vertex) == 2 and all(_is_coordinate(v) for v in vertex)
        ):
            raise InputError(
                "Building polygon vertices must be pairs of finite numbers of a plausible size."
            )
        ring.append((Fraction(vertex[0]), Fraction(vertex[1])))
    if len(ring) > 1 and ring[0] == ring[-1]:
        ring.pop()
    if len(ring) < 3 or len(set(ring)) != len(ring):
        raise InputError("Building polygon needs at least three vertices and no repeated ones.")
    count = len(ring)
    for i in range(count):
        a, b, c = ring[i], ring[(i + 1) % count], ring[(i + 2) % count]
        if _side(a, b, c) == 0 and not _in_box(a, c, b):
            raise InputError("Building polygon folds back on itself.")
        for j in range(i + 2, count):
            if (j + 1) % count != i and _segments_meet(a, b, ring[j], ring[(j + 1) % count]):
                raise InputError("Building polygon crosses or touches itself.")
    return ring


def _clip(ring: list[Point], axis: int, limit: Fraction, keep_above: bool) -> list[Point]:
    """Sutherland-Hodgman step against one axis-parallel line."""
    sign = 1 if keep_above else -1
    result: list[Point] = []
    for i, current in enumerate(ring):
        previous = ring[i - 1]
        inside, was_inside = (sign * (p[axis] - limit) >= 0 for p in (current, previous))
        if inside != was_inside:
            share = (limit - previous[axis]) / (current[axis] - previous[axis])
            crossing = [previous[k] + share * (current[k] - previous[k]) for k in (0, 1)]
            result.append((crossing[0], crossing[1]))
        if inside:
            result.append(current)
    return result


def overlap(ring: list[Point], grid: Grid, comparison: np.ndarray, sensitive: np.ndarray) -> dict:
    """Split the footprint area by what is known about the cells beneath it."""
    total = abs(_doubled_area(ring)) / 2
    areas = dict.fromkeys(("candidate", "candidate_threshold_sensitive", "unknown", "covered"), 0)
    for row in range(grid.rows):
        for col in range(grid.cols):
            west, south, east, north = map(Fraction, grid.cell_bounds(row, col))
            part = ring
            for axis, limit, above in (
                (0, west, True),
                (0, east, False),
                (1, south, True),
                (1, north, False),
            ):
                part = _clip(part, axis, limit, above)
            area = abs(_doubled_area(part)) / 2
            areas["covered"] += area
            if comparison[row, col] == UNKNOWN:
                areas["unknown"] += area
            elif comparison[row, col] == CANDIDATE:
                areas["candidate"] += area
                if sensitive[row, col]:
                    areas["candidate_threshold_sensitive"] += area
    return {
        "footprint_m2": float(total),
        "newly_detected_candidate_overlap_m2": float(areas["candidate"]),
        "of_which_threshold_sensitive_m2": float(areas["candidate_threshold_sensitive"]),
        # Reported separately so a very small stable part is not lost inside a large sum.
        "of_which_not_threshold_sensitive_m2": float(
            areas["candidate"] - areas["candidate_threshold_sensitive"]
        ),
        "unknown_overlap_m2": float(areas["unknown"]),
        "outside_coverage_m2": float(total - areas["covered"]),
    }
