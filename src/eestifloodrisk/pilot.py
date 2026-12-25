"""Whether a place is in the pilot square, and whether it is close to the edge.

The square is a project choice, not an official boundary. The official station position supports
only the anchor the square was placed around.
"""

from fractions import Fraction

from eestifloodrisk.projection import Number, _require_finite

# EPSG:3301 metres. The west and south edges belong to the square, the east and north ones do not.
WEST, EAST = 658_440, 660_440
SOUTH, NORTH = 6_473_300, 6_475_300
EDGE_MARGIN = 2  # metres


def pilot_coverage(easting: Number, northing: Number) -> tuple[bool, bool]:
    """(inside the square, within 2 m of its perimeter), decided exactly on the values given."""
    _require_finite("easting", easting)
    _require_finite("northing", northing)
    inside = WEST <= easting < EAST and SOUTH <= northing < NORTH
    # Python compares numbers of different types exactly. Settling distant places this way also
    # keeps values with huge exponents away from the fractions below.
    if not (
        WEST - EDGE_MARGIN <= easting <= EAST + EDGE_MARGIN
        and SOUTH - EDGE_MARGIN <= northing <= NORTH + EDGE_MARGIN
    ):
        return inside, False
    east, north = Fraction(easting), Fraction(northing)
    beyond_east = max(WEST - east, east - EAST, 0)
    beyond_north = max(SOUTH - north, north - NORTH, 0)
    if beyond_east or beyond_north:
        return inside, beyond_east**2 + beyond_north**2 <= EDGE_MARGIN**2
    return inside, min(east - WEST, EAST - east, north - SOUTH, NORTH - north) <= EDGE_MARGIN
