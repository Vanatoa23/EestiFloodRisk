"""Point in polygon and distance to an edge, compared with hand results and a second method."""

import math
import random
from decimal import Decimal, localcontext
from fractions import Fraction

import pytest

from eestifloodrisk.gml import SCALE, SourceError, contains, edge_distance, read_page, scaled
from eestifloodrisk.hazard import Reply, look_up

EAST, NORTH = 500_050, 6_500_050  # an invented round position
SRS = "urn:ogc:def:crs:EPSG::3301"
TINY = Fraction(1, 10**25)
SQUARE = [(-10, -10), (-10, 10), (10, 10), (10, -10)]
HOLE = [(-5, -5), (-5, 5), (5, 5), (5, -5)]


def number(value) -> str:
    """The exact decimal text of a number with at most 30 decimals."""
    whole = Fraction(value) * 10**30
    assert whole.denominator == 1
    with localcontext(prec=60):
        return f"{Decimal(whole.numerator).scaleb(-30):f}"


def ring_xml(corners):
    """Corners are (north, east) in metres from the round position; the ring is closed here."""
    closed = [*corners, corners[0]]
    text = " ".join(
        f"{number(NORTH + Fraction(n))} {number(EAST + Fraction(e))}" for n, e in closed
    )
    return f"<g:LinearRing><g:posList>{text}</g:posList></g:LinearRing>"


def polygon_xml(rings, attributes=""):
    exterior, *holes = rings
    inner = "".join(f"<g:interior>{ring_xml(hole)}</g:interior>" for hole in holes)
    return (
        f"<g:Polygon {attributes}><g:exterior>{ring_xml(exterior)}</g:exterior>{inner}</g:Polygon>"
    )


def body(*features, name="zone"):
    """Each feature is a list of polygons, each polygon a list of rings, the exterior first."""
    members = ""
    for index, polygons in enumerate(features):
        if len(polygons) == 1:
            shape = polygon_xml(polygons[0], f'srsName="{SRS}"')
        else:
            parts = "".join(
                f"<g:surfaceMember>{polygon_xml(p)}</g:surfaceMember>" for p in polygons
            )
            shape = f'<g:MultiSurface srsName="{SRS}">{parts}</g:MultiSurface>'
        members += (
            f'<w:member><t:{name} g:id="a.{index}"><t:shape>{shape}</t:shape></t:{name}></w:member>'
        )
    return (
        '<w:FeatureCollection xmlns:w="http://www.opengis.net/wfs/2.0" '
        'xmlns:g="http://www.opengis.net/gml/3.2" xmlns:t="http://example.org/invented" '
        f'numberMatched="{len(features)}" numberReturned="{len(features)}">'
        f"{members}</w:FeatureCollection>"
    ).encode()


def features_of(*features):
    return read_page("text/xml", body(*features), "zone").features


def at(north, east):
    place = NORTH + Fraction(north), EAST + Fraction(east)
    return tuple(int(value * SCALE) for value in place)


def result(polygons, north=0, east=0):
    (feature,) = features_of(polygons)
    return contains(feature, at(north, east))


INSIDE, OUTSIDE, ON_EDGE = (True, False), (False, False), (True, True)


@pytest.mark.parametrize(
    ("north", "east", "expected"),
    [
        (7, 7, INSIDE),
        (0, 7, INSIDE),  # level with no corner
        (5, 7, INSIDE),  # level with a corner of the hole
        (0, 0, OUTSIDE),  # in the hole
        (0, 11, OUTSIDE),
        (0, -11, OUTSIDE),
        (11, 0, OUTSIDE),
        (10, 11, OUTSIDE),  # in line with an edge
        (10, -11, OUTSIDE),
        (10, 0, ON_EDGE),
        (0, 10, ON_EDGE),
        (0, -10, ON_EDGE),
        (-10, 3, ON_EDGE),
        (10, 10, ON_EDGE),
        (-10, -10, ON_EDGE),
        (5, 0, ON_EDGE),
        (0, -5, ON_EDGE),
        (5, 5, ON_EDGE),
    ],
)
def test_square_with_a_hole(north, east, expected):
    for square in (SQUARE, SQUARE[::-1]):
        for hole in (HOLE, HOLE[::-1]):
            assert result([[square, hole]], north, east) == expected


def test_any_part_of_a_feature_is_enough():
    other = [(20, 20), (20, 30), (30, 30), (30, 20)]
    assert result([[other], [SQUARE]]) == INSIDE
    assert result([[SQUARE, HOLE], [other]]) == OUTSIDE
    # An area that fills the hole of another part belongs to the feature.
    assert result([[SQUARE, HOLE], [HOLE]]) == INSIDE
    assert result([[SQUARE, HOLE], [HOLE]], 5, 0) == ON_EDGE


def test_corners_level_with_the_point_are_counted_once():
    diamond = [(-10, 0), (0, 10), (10, 0), (0, -10)]
    assert result([[diamond]]) == INSIDE
    assert result([[diamond]], 0, -11) == OUTSIDE
    assert result([[diamond]], 10, -5) == OUTSIDE
    notch = [(-10, -10), (-10, 10), (10, 10), (0, 5), (10, 0), (0, -5), (10, -10)]
    assert result([[notch]], 0, 0) == INSIDE
    assert result([[notch]], 0, -9) == INSIDE
    assert result([[notch]], 0, -11) == OUTSIDE
    assert result([[notch]], 5, 5) == OUTSIDE


@pytest.mark.parametrize(("move", "expected"), [(-TINY, INSIDE), (0, ON_EDGE), (TINY, OUTSIDE)])
def test_a_hair_beside_an_edge(move, expected):
    assert result([[SQUARE]], 0, 10 + move) == expected
    assert result([[SQUARE]], 10 + move, 0) == expected
    # A sloping edge: the exact point (1, 3) lies on the line from (0, 0) to (2, 6).
    triangle = [(0, 0), (2, 6), (2, 0)]
    assert result([[triangle]], 1, 3 + move) == expected


@pytest.mark.parametrize(("move", "expected"), [(-TINY, INSIDE), (0, ON_EDGE), (TINY, OUTSIDE)])
def test_a_hair_beside_an_edge_through_the_whole_lookup(move, expected):
    first = "ms:yua_nodir_toenaosus_1_10_aasta_jooksul"

    def fetch(url, **_):
        name = first.removeprefix("ms:")
        answer = body([[SQUARE]], name=name) if name in url else body()
        return Reply(200, "text/xml", answer)

    easting = Decimal(number(EAST + 10 + move))
    layer = look_up(easting, Decimal(NORTH), fetch=fetch)["layers"][0]
    inside, on_edge = expected
    assert layer["state"] == ("EDITION_UNKNOWN" if inside else "NO_DETERMINATION")
    assert [match["on_edge"] for match in layer["features"]] == ([on_edge] if inside else [])
    assert layer["edge_distance_m"] == 0


def test_scaling_is_exact():
    assert scaled(Decimal("6669999." + "9" * 30)) == 6_670_000 * 10**30 - 1
    assert scaled(Decimal("5E+5")) == 500_000 * 10**30


# A second, independent method: exact crossing points as fractions, with the ray going north.


def reference(polygons, north, east):
    inside = on_edge = False
    for rings in polygons:
        sides = []
        for ring in rings:
            crossings, touching = 0, False
            for (n1, e1), (n2, e2) in zip(ring, [*ring[1:], ring[0]], strict=True):
                if e1 == e2:
                    touching |= east == e1 and min(n1, n2) <= north <= max(n1, n2)
                    continue
                if min(e1, e2) <= east <= max(e1, e2):
                    crossing = n1 + Fraction(east - e1) * (n2 - n1) / (e2 - e1)
                    touching |= crossing == north
                    crossings += east < max(e1, e2) and crossing > north
            sides.append(crossings % 2 == 1)
            on_edge |= touching
        inside |= sides[0] and not any(sides[1:])
    return inside or on_edge, on_edge


def reference_distance(polygons, north, east):
    """Shortest distance by comparing the ends of every edge with the foot of the perpendicular."""
    best = math.inf
    for ring in (ring for rings in polygons for ring in rings):
        for (n1, e1), (n2, e2) in zip(ring, [*ring[1:], ring[0]], strict=True):
            length = Fraction((n2 - n1) ** 2 + (e2 - e1) ** 2)
            share = ((north - n1) * (n2 - n1) + (east - e1) * (e2 - e1)) / length if length else 0
            share = min(max(share, 0), 1)
            foot = n1 + share * (n2 - n1), e1 + share * (e2 - e1)
            best = min(best, (north - foot[0]) ** 2 + (east - foot[1]) ** 2)
    return best


def star(generator, centre, size):
    """A ring that does not cross itself: corners in order of their direction from the centre."""
    corners = {}
    for _ in range(generator.randint(3, 12)):
        n, e = generator.randint(-size, size), generator.randint(-size, size)
        if n or e:
            corners[math.atan2(n, e)] = (centre[0] + n, centre[1] + e)
    return [corners[direction] for direction in sorted(corners)]


def area(ring):
    return sum(a[0] * b[1] - a[1] * b[0] for a, b in zip(ring, [*ring[1:], ring[0]], strict=True))


def test_random_shapes_agree_with_the_second_method():
    generator = random.Random(25)
    seen = {INSIDE: 0, OUTSIDE: 0, ON_EDGE: 0}
    distances = 0
    for _ in range(400):
        polygons = []
        while len(polygons) < generator.randint(1, 3):
            centre = generator.randint(-6, 6), generator.randint(-6, 6)
            rings = [star(generator, centre, 9), star(generator, centre, 3)]
            if all(len(ring) >= 3 and area(ring) for ring in rings):
                polygons.append(rings[: generator.randint(1, 2)])
        (feature,) = features_of(polygons)
        for _ in range(12):
            place = [Fraction(generator.randint(-12, 12), generator.choice((1, 2))) for _ in "ne"]
            expected = reference(polygons, *place)
            assert contains(feature, at(*place)) == expected, (polygons, place)
            seen[expected] += 1
            squared = reference_distance(polygons, *place)
            assert edge_distance([feature], at(*place)) == pytest.approx(
                math.sqrt(squared), abs=0.0050001
            )
            distances += 1
    assert min(seen.values()) > 200
    assert distances == 4800


# Distance

FAR = [(0, 0), (0, 40), (40, 40), (40, 0)]


@pytest.mark.parametrize(
    ("north", "east", "expected"),
    [
        (20, 20, 20.0),  # inside counts too
        (20, 39, 1.0),
        (-3, -4, 5.0),  # nearest to a corner
        (0, 7, 0.0),
        (-100, 20, 100.0),  # exactly 100 m
        (-100 - TINY, 20, None),
        (-60, -80, 100.0),
        (-60, -80 - TINY, None),
        (Fraction("-99.999"), 20, 100.0),  # rounded, but within the limit
        (Fraction("-0.004999"), 20, 0.0),
        (Fraction("-0.005"), 20, 0.01),  # halves go up
        (Fraction("-12.344"), 20, 12.34),
        (Fraction("-12.345"), 20, 12.35),
        (-1, -1, 1.41),
    ],
)
def test_distance_to_the_nearest_edge(north, east, expected):
    assert edge_distance(features_of([[FAR]]), at(north, east)) == expected


def test_distance_to_a_sloping_edge_uses_the_perpendicular():
    triangle = [(0, 0), (30, 40), (0, 40)]  # the slope has length 50
    assert edge_distance(features_of([[triangle]]), at(15, 20)) == 0.0
    assert edge_distance(features_of([[triangle]]), at(15 + 4, 20 - 3)) == 5.0


def test_distance_uses_holes_and_every_feature():
    assert edge_distance(features_of([[SQUARE, HOLE]]), at(0, 4)) == 1.0
    near = [(0, 60), (0, 70), (10, 70), (10, 60)]
    features = features_of([[SQUARE]], [[near]])
    assert edge_distance(features, at(5, 57)) == 3.0
    assert edge_distance([], at(0, 0)) is None


def test_a_long_edge_with_distant_ends_is_found():
    wide = [(-50, -200_000), (-50, 200_000), (-90, 200_000), (-90, -200_000)]
    assert edge_distance(features_of([[wide]]), at(0, 0)) == 50.0


def test_non_zero_area_is_decided_exactly():
    sliver = [(0, 0), (0, 10), (Fraction(1, 10**30), 5)]
    assert len(features_of([[sliver]])) == 1
    with pytest.raises(SourceError, match="invalid_geometry"):
        features_of([[[(0, 0), (0, 10), (0, 5)]]])
