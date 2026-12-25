"""Ring rules, distance and rounding of the river command, on invented shapes only."""

import math
import random
import time
from decimal import Decimal, localcontext
from fractions import Fraction

import pytest

from eestifloodrisk.river import RiverError, nearest, read_outline

WEST, EAST, SOUTH, NORTH = 658440, 660440, 6473300, 6475300
MIDDLE = (659440, 6474300)  # 1000 m from every side of the pilot square


def ring_text(corners, kind):
    """Corners are (easting, northing). The file has the northing first."""
    written = " ".join(f"{north} {east}" for east, north in corners)
    return (
        f"<gml:{kind}><gml:LinearRing><gml:posList>{written}</gml:posList></gml:LinearRing>"
        f"</gml:{kind}>"
    )


def outline(*features, matched=None):
    """Each feature is a list of polygons. Each polygon is an exterior ring and its holes."""
    srs = 'srsName="urn:ogc:def:crs:EPSG::3301"'
    members = ""
    for polygons in features:
        surfaces = "".join(
            "<gml:surfaceMember><gml:Polygon>"
            + "".join(
                ring_text(ring, "interior" if number else "exterior")
                for number, ring in enumerate(rings)
            )
            + "</gml:Polygon></gml:surfaceMember>"
            for rings in polygons
        )
        members += (
            "<wfs:member><etak:e_203_vooluveekogu_a><etak:nimetus>Emajõgi</etak:nimetus>"
            f"<etak:shape><gml:MultiSurface {srs}>{surfaces}</gml:MultiSurface></etak:shape>"
            "</etak:e_203_vooluveekogu_a></wfs:member>"
        )
    text = (
        '<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs/2.0" '
        'xmlns:gml="http://www.opengis.net/gml/3.2" xmlns:etak="ee.maaamet.etak" '
        f'numberMatched="{matched or len(features)}" numberReturned="{len(features)}">'
        f"{members}</wfs:FeatureCollection>"
    )
    return read_outline(text.encode("utf-8"))


def closed(*corners):
    return [*corners, corners[0]]


def box(west, south, east, north):
    return closed((west, south), (east, south), (east, north), (west, north))


def near_middle(*corners):
    return closed(*((MIDDLE[0] + east, MIDDLE[1] + north) for east, north in corners))


def refused(*rings):
    with pytest.raises(RiverError) as caught:
        outline([rings])
    return caught.value.reason


# --- Where the place is ---

LAKE = [box(659000, 6474000, 659400, 6474400), box(659100, 6474100, 659300, 6474300)]


@pytest.mark.parametrize(
    ("easting", "northing", "state", "distance"),
    [
        (659050, 6474050, "WITHIN", 0),
        (659000, 6474200, "WITHIN", 0),  # on an edge
        (659200, 6474400, "WITHIN", 0),
        (659400, 6474400, "WITHIN", 0),  # on a corner
        (659200, 6474200, "NEAREST", 100),  # in the hole
        (659110, 6474200, "NEAREST", 10),
        (659100, 6474200, "WITHIN", 0),  # on an edge of the hole
        (659300, 6474300, "WITHIN", 0),  # on a corner of the hole
        (Decimal("658999.99999999999999999999"), 6474200, "NEAREST", 0),
        (Decimal("659100.00000000000000000001"), 6474200, "NEAREST", 0),
        (659430, 6474440, "NEAREST", 50),  # 30 east and 40 north of a corner
    ],
)
def test_inside_on_edges_and_in_a_hole(easting, northing, state, distance):
    answer = nearest(outline([LAKE]), easting, northing)
    assert (answer.state, answer.shown_m, answer.complete) == (state, distance, True)
    assert answer.distance_m == pytest.approx(distance, abs=1e-9)
    assert (answer.distance_m == 0) == (state == "WITHIN")


FIRST, SECOND = [box(659000, 6474000, 659100, 6474100)], [box(659800, 6474000, 659900, 6474100)]


@pytest.mark.parametrize("found", [([FIRST, SECOND],), ([FIRST], [SECOND])])
def test_every_part_and_every_feature_counts(found):
    shape = outline(*found)
    assert nearest(shape, 659050, 6474050).state == "WITHIN"
    assert nearest(shape, 659850, 6474050).state == "WITHIN"
    assert nearest(shape, 659110, 6474050)[:2] == ("NEAREST", 10)
    assert nearest(shape, 659780, 6474050)[:2] == ("NEAREST", 20)


@pytest.mark.parametrize("other_first", [True, False])
def test_overlapping_polygons_are_one_area(other_first):
    other = [box(659150, 6474150, 659500, 6474250)]  # covers part of the hole of LAKE
    parts = [other, LAKE] if other_first else [LAKE, other]
    shape = outline(parts)
    assert nearest(shape, 659200, 6474200).state == "WITHIN"  # hole of one, inside the other
    assert nearest(shape, 659350, 6474200).state == "WITHIN"  # inside both
    assert nearest(shape, 659200, 6474270)[:2] == ("NEAREST", 20)  # still in the hole


def test_polygons_may_share_an_edge_or_a_corner():
    shape = outline(
        [[box(659000, 6474000, 659100, 6474100)], [box(659100, 6474000, 659200, 6474100)]],
        [[box(659200, 6474100, 659300, 6474200)]],
    )
    assert nearest(shape, 659100, 6474050).state == "WITHIN"
    assert nearest(shape, 659200, 6474100).state == "WITHIN"


# --- Distance ---


def test_distance_to_a_slanted_edge():
    # The line through (0, 50) and (100, -25) is 3x + 4y = 200, so 40 m from the middle.
    shape = outline([[near_middle((0, 50), (100, -25), (200, 200))]])
    answer = nearest(shape, *MIDDLE)
    assert answer[:2] == ("NEAREST", 40)
    assert answer.distance_m == pytest.approx(40, abs=1e-12)


def test_distance_to_a_long_edge_with_distant_ends():
    shape = outline([[near_middle((-990, -7), (990, -7), (0, -900))]])
    assert nearest(shape, *MIDDLE)[:2] == ("NEAREST", 7)


@pytest.mark.parametrize("east", [-1, 1])
@pytest.mark.parametrize("north", [-1, 1])
def test_distance_to_a_corner(east, north):
    # The nearest point is the corner, although the lines of both edges pass closer.
    shape = outline(
        [[near_middle((30 * east, 40 * north), (300 * east, 45 * north), (32 * east, 400 * north))]]
    )
    answer = nearest(shape, *MIDDLE)
    assert answer[:2] == ("NEAREST", 50)
    assert answer.distance_m == pytest.approx(50, abs=1e-12)


@pytest.mark.parametrize("kind", [int, float, Decimal])
def test_kinds_of_number_give_the_same_answer(kind):
    shape = outline([[near_middle((0, 50), (100, -25), (200, 200))]])
    assert nearest(shape, kind(MIDDLE[0]), kind(MIDDLE[1])) == nearest(shape, *MIDDLE)


def test_a_float_is_taken_at_its_exact_value():
    easting = math.nextafter(659000.1, 0)  # needs 33 binary digits after the point
    assert Fraction(easting).denominator > 2**30
    exact = f"{Decimal(easting):f}"
    assert len(exact) > 37  # the file could not hold it, so test both sides of it instead
    below = Decimal(exact[:37])
    with localcontext(prec=60):
        above = below + Decimal("1e-30")
    for edge, state in ((below, "WITHIN"), (above, "NEAREST")):
        shape = outline([[box(edge, 6474000, 659500, 6474400)]])
        assert nearest(shape, easting, 6474200).state == state


# --- Could a part outside the file be nearer? ---

TINY = Decimal("0.00000000000000000001")


@pytest.mark.parametrize("side", ["west", "east", "south", "north"])
@pytest.mark.parametrize(
    ("beyond", "state"), [(-TINY, "NEAREST"), (Decimal(0), "NEAREST"), (TINY, "AT_MOST")]
)
@pytest.mark.parametrize("matched", [None, "unknown"])
def test_the_nearest_side_of_the_square_decides(side, beyond, state, matched):
    # The place is 100 m from one side. The river begins 100 m away in the other direction.
    start = 100 + beyond
    place, river = {
        "west": ((WEST + 100, 6474300), box(WEST + 100 + start, 6474000, 660000, 6474600)),
        "east": ((EAST - 100, 6474300), box(659000, 6474000, EAST - 100 - start, 6474600)),
        "south": ((659440, SOUTH + 100), box(659000, SOUTH + 100 + start, 659800, 6475000)),
        "north": ((659440, NORTH - 100), box(659000, 6474000, 659800, NORTH - 100 - start)),
    }[side]
    answer = nearest(outline([[river]], matched=matched), *place)
    expected = ("AT_MOST", False) if matched else (state, True)
    assert (answer.state, answer.complete) == expected
    assert answer.shown_m == (101 if beyond > 0 else 100)


@pytest.mark.parametrize(
    ("distance", "to_nearest", "up"),
    [
        ("0.00000000000000000001", 0, 1),
        ("0.49999999999999999999", 0, 1),
        ("0.5", 1, 1),
        ("1", 1, 1),
        ("1.00000000000000000001", 1, 2),
        ("1.49999999999999999999", 1, 2),
        ("1.5", 2, 2),
        ("2.5", 3, 3),
        ("7.1", 7, 8),
    ],
)
def test_rounding(distance, to_nearest, up):
    easting = MIDDLE[0] + Decimal(distance)
    river = [[box(easting, 6474000, 659800, 6474600)]]
    answer = nearest(outline(river), *MIDDLE)
    assert answer[:2] == ("NEAREST", to_nearest)
    assert answer.distance_m == pytest.approx(float(distance), rel=1e-12)
    assert nearest(outline(river, matched="unknown"), *MIDDLE)[:2] == ("AT_MOST", up)


def test_rounding_up_also_applies_when_the_edge_of_the_square_is_near():
    # 10 m from the west side; the river starts 20.2 m away.
    river = outline([[box(Decimal("658470.2"), 6474000, 659800, 6474600)]])
    assert nearest(river, 658450, 6474300)[:2] == ("AT_MOST", 21)
    assert nearest(river, 658450, 6474300).complete


def test_an_incomplete_file_can_still_show_that_a_place_is_within():
    answer = nearest(outline([LAKE], matched=7), 659050, 6474050)
    assert answer == ("WITHIN", 0, 0.0, False)


# --- Which places are accepted ---


@pytest.mark.parametrize(
    ("easting", "northing", "accepted"),
    [
        (WEST, 6474300, True),
        (659440, SOUTH, True),
        (WEST, SOUTH, True),
        (EAST, 6474300, False),
        (659440, NORTH, False),
        (math.nextafter(EAST, 0), math.nextafter(NORTH, 0), True),
        (math.nextafter(WEST, 0), 6474300, False),
        (659440, math.nextafter(SOUTH, 0), False),
        (Decimal("658439.99999999999999999999999999"), 6474300, False),
        (0, 0, False),
        (10**400, 6474300, False),
        (659440, -(10**400), False),
        (6474300, 659440, False),
    ],
)
def test_edges_of_the_pilot_square(easting, northing, accepted):
    shape = outline([LAKE])
    if accepted:
        assert nearest(shape, easting, northing).state in ("NEAREST", "AT_MOST")
        return
    with pytest.raises(RiverError) as caught:
        nearest(shape, easting, northing)
    assert caught.value.reason == "outside_pilot"


@pytest.mark.parametrize(
    "bad",
    [
        True,
        None,
        "659440",
        1j,
        Fraction(659440),
        math.nan,
        math.inf,
        Decimal("NaN"),
        Decimal("sNaN"),
        Decimal("Infinity"),
        Decimal("659440." + "0" * 31),
        Decimal("0e10"),
        Decimal("1e-999999"),
    ],
)
def test_unusable_positions(bad):
    shape = outline([LAKE])
    for place in ((bad, 6474300), (659440, bad)):
        with pytest.raises(RiverError) as caught:
            nearest(shape, *place)
        assert caught.value.reason == "position_unusable"


# --- Ring rules ---

OUTER = near_middle((0, 0), (100, 0), (100, 100), (0, 100))


@pytest.mark.parametrize(
    "corners",
    [
        [(0, 0), (100, 0), (100, 100), (0, 100)],  # not closed
        [(0, 0), (100, 0), (0, 0)],  # there and back
        [(0, 0), (0, 0), (100, 0), (0, 0), (0, 0)],
        [(0, 0), (0, 0), (0, 0), (0, 0)],
        [(0, 0), (50, 0), (100, 0), (0, 0)],  # no area
        [(0, 0), (100, 100), (100, 0), (0, 100), (0, 0)],  # bow tie, no area
        [(0, 0), (100, 100), (100, 0), (0, 90), (0, 0)],  # bow tie with an area
        [(0, 0), (100, 0), (100, 50), (150, 50), (100, 50), (100, 100), (0, 0)],  # spike
        [(0, 0), (100, 0), (100, 50), (100, 20), (100, 100), (0, 0)],  # turns back on an edge
        [(0, 0), (100, 0), (50, 0), (50, 100), (0, 0)],  # spike along an edge
        [(0, 0), (100, 0), (100, 100), (50, 0), (0, 100), (0, 0)],  # corner on an edge
        [(0, 0), (50, 50), (100, 0), (100, 100), (50, 50), (0, 100), (0, 0)],  # corner twice
        [(0, 0), (100, 0), (100, 100), (40, 100), (40, -10), (0, 100), (0, 0)],  # crossing
        [(0, 0), (90, 0), (90, 50), (30, 50), (30, 0), (60, 0), (60, 90), (0, 90), (0, 0)],
        # Only testing neighbouring edges finds the first, only repeated corners the second.
        [(0, 0), (0, 30), (20, 20), (10, 20), (10, 30), (0, 0)],
        [(10, 0), (30, 30), (0, 30), (10, 0), (30, 30), (10, 0)],
    ],
)
@pytest.mark.parametrize("turned", [False, True])
@pytest.mark.parametrize("backwards", [False, True])
def test_a_ring_that_is_not_simple_is_refused(corners, turned, backwards):
    ring = [(north, east) if turned else (east, north) for east, north in corners]
    ring = [(MIDDLE[0] + east, MIDDLE[1] + north) for east, north in ring]
    assert refused(ring[::-1] if backwards else ring) == "invalid_geometry"


def test_an_empty_ring_is_refused():
    assert refused([]) == "invalid_geometry"


@pytest.mark.parametrize(
    "holes",
    [
        [[(200, 200), (210, 200), (210, 210)]],  # outside
        [[(-50, -50), (150, -50), (150, 150), (-50, 150)]],  # around the exterior ring
        [[(50, 50), (150, 50), (150, 60)]],  # crosses the exterior ring
        [[(0, 0), (50, 20), (20, 50)]],  # shares a corner
        [[(0, 50), (50, 20), (50, 80)]],  # a corner on an edge
        [[(20, 0), (80, 0), (50, 50)]],  # shares a part of an edge
        [[(0, 0), (100, 0), (100, 100), (0, 100)]],  # the same ring again
        [[(10, 10), (90, 10), (90, 90), (10, 90)], [(40, 40), (60, 40), (60, 60)]],  # nested
        [[(40, 40), (60, 40), (60, 60)], [(10, 10), (90, 10), (90, 90), (10, 90)]],
        [[(10, 10), (50, 10), (50, 50), (10, 50)], [(50, 50), (90, 50), (90, 90)]],  # touch
        [[(10, 10), (50, 10), (50, 50), (10, 50)], [(40, 40), (90, 50), (90, 90)]],  # cross
    ],
)
@pytest.mark.parametrize("backwards", [False, True])
def test_a_hole_in_the_wrong_place_is_refused(holes, backwards):
    rings = [near_middle(*hole)[:: -1 if backwards else 1] for hole in holes]
    assert refused(OUTER, *rings) == "invalid_geometry"


@pytest.mark.parametrize("backwards", [False, True])
def test_holes_side_by_side_and_above_each_other_are_accepted(backwards):
    holes = [
        near_middle((east, north), (east + 10, north), (east + 10, north + 10), (east, north + 10))
        for east in (10, 40, 70)
        for north in (10, 40, 70)
    ]
    shape = outline([[OUTER, *(hole[:: -1 if backwards else 1] for hole in holes)]])
    answers = [
        nearest(shape, MIDDLE[0] + east, MIDDLE[1] + north)[:2]
        for east in (15, 45, 75)
        for north in (15, 45, 75)
    ]
    assert answers == [("NEAREST", 5)] * 9
    assert nearest(shape, MIDDLE[0] + 30, MIDDLE[1] + 30).state == "WITHIN"


def test_repeated_positions_count_as_one():
    plain, repeated = OUTER, [corner for corner in OUTER for _ in range(3)]
    assert outline([[repeated]]) == outline([[plain]])


def test_equal_numbers_written_differently_close_a_ring():
    ring = [*OUTER[:-1], (f"{OUTER[0][0]}.000", f"{OUTER[0][1]}e0")]
    assert outline([[ring]]) == outline([[OUTER]])


def test_the_smallest_possible_crossing_is_found():
    east, north = MIDDLE
    above, below = f"{north}.{'0' * 29}1", f"{north - 1}.{'9' * 30}"
    for tip, valid in ((above, True), (north, False), (below, False)):
        ring = closed(
            (east, north),
            (east + 100, north),
            (east + 100, north + 50),
            (east + 50, tip),
            (east, north + 50),
        )
        if valid:
            assert len(outline([[ring]]).polygons) == 1
        else:
            assert refused(ring) == "invalid_geometry"


# --- A second, independent method ---


def crosses(p, q, r, s):
    """Whether two closed segments share a point, by solving for the point with fractions."""
    a, b = (q[0] - p[0], q[1] - p[1]), (s[0] - r[0], s[1] - r[1])
    gap = (r[0] - p[0], r[1] - p[1])
    size = a[0] * b[1] - a[1] * b[0]
    if size:
        first = Fraction(gap[0] * b[1] - gap[1] * b[0], size)
        second = Fraction(gap[0] * a[1] - gap[1] * a[0], size)
        return 0 <= first <= 1 and 0 <= second <= 1
    if gap[0] * a[1] != gap[1] * a[0]:
        return False
    axis = 0 if a[0] else 1
    return max(min(p[axis], q[axis]), min(r[axis], s[axis])) <= min(
        max(p[axis], q[axis]), max(r[axis], s[axis])
    )


def winds_around(point, corners):
    """Whether a ring goes around a point, from the sum of the angles at which it is seen."""
    seen = [math.atan2(y - point[1], x - point[0]) for x, y in corners]
    turns = [
        math.remainder(after - before, 2 * math.pi)
        for before, after in zip(seen, [*seen[1:], seen[0]], strict=True)
    ]
    return abs(sum(turns)) > math.pi


def segments(corners):
    return list(zip(corners, [*corners[1:], corners[0]], strict=True))


def is_simple(corners):
    """Every pair of edges is compared. Neighbours may share only their common corner."""
    edges = segments(corners)
    count = len(edges)
    for i in range(count):
        for j in range(i + 1, count):
            if j == i + 1 or (i == 0 and j == count - 1):
                first, second = (edges[j], edges[i]) if j != i + 1 else (edges[i], edges[j])
                (p, q), (_, r) = first, second
                along = (p[0] - q[0]) * (r[0] - q[0]) + (p[1] - q[1]) * (r[1] - q[1])
                side = (p[0] - q[0]) * (r[1] - q[1]) - (p[1] - q[1]) * (r[0] - q[0])
                if side == 0 and along > 0:
                    return False
            elif crosses(*edges[i], *edges[j]):
                return False
    return True


def is_valid(rings):
    exterior, *holes = rings
    if not all(is_simple(ring) for ring in rings):
        return False
    for i, one in enumerate(rings):
        for other in rings[i + 1 :]:
            if any(crosses(*a, *b) for a in segments(one) for b in segments(other)):
                return False
    return all(winds_around(hole[0], exterior) for hole in holes) and not any(
        winds_around(hole[0], other) for hole in holes for other in holes if other is not hole
    )


def random_ring(source, centre, size, count):
    corners = []
    while len(corners) < count:
        corner = tuple(middle + source.randint(-size, size) for middle in centre)
        if corner not in corners[-1:] and not (len(corners) == count - 1 and corner == corners[0]):
            corners.append(corner)
    if source.random() < 0.6:  # in order of direction, so that many rings are simple
        corners = sorted(set(corners), key=lambda c: math.atan2(c[1] - centre[1], c[0] - centre[0]))
    return corners


def test_ring_rules_agree_with_comparing_every_pair_of_edges():
    source = random.Random(26)
    seen = {True: 0, False: 0}
    with_holes = 0
    for _ in range(3000):
        size = source.choice([3, 6, 40])  # small sizes make touching and overlapping common
        rings = [random_ring(source, (0, 0), size, source.randint(3, 9))]
        for _ in range(source.choice([0, 0, 1, 2])):
            centre = source.randint(-size, size) // 2, source.randint(-size, size) // 2
            rings.append(random_ring(source, centre, max(1, size // 4), 3))
        if any(len(ring) < 3 for ring in rings):
            continue
        expected = is_valid(rings)
        try:
            outline([[near_middle(*ring) for ring in rings]])
            accepted = True
        except RiverError as error:
            assert error.reason == "invalid_geometry"
            accepted = False
        assert accepted == expected, rings
        seen[expected] += 1
        with_holes += expected and len(rings) > 1
    assert min(seen.values()) > 300
    assert with_holes > 50


def slow_distance(point, rings):
    """Distance to a polygon with floats, from the foot of the perpendicular on each edge."""
    if winds_around(point, rings[0]) and not any(winds_around(point, hole) for hole in rings[1:]):
        return 0.0
    best = math.inf
    for ring in rings:
        for (x1, y1), (x2, y2) in segments(ring):
            share = ((point[0] - x1) * (x2 - x1) + (point[1] - y1) * (y2 - y1)) / (
                (x2 - x1) ** 2 + (y2 - y1) ** 2
            )
            share = min(1.0, max(0.0, share))
            foot = x1 + share * (x2 - x1), y1 + share * (y2 - y1)
            best = min(best, math.dist(point, foot))
    return best


def test_distances_agree_with_a_second_method():
    source = random.Random(2026)
    checked = inside = 0
    while checked < 400:
        polygons = []
        for _ in range(source.randint(1, 3)):
            centre = source.randint(-300, 300), source.randint(-300, 300)
            rings = [random_ring(source, centre, 150, source.randint(3, 8))]
            hole = random_ring(source, centre, 30, 3)
            if is_valid([*rings, hole]):
                rings.append(hole)
            if is_valid(rings):
                polygons.append(rings)
        if not polygons:
            continue
        shape = outline([[near_middle(*ring) for ring in rings] for rings in polygons])
        place = tuple(middle + source.uniform(-160, 160) for middle in centre)
        expected = min(slow_distance(place, rings) for rings in polygons)
        answer = nearest(shape, MIDDLE[0] + place[0], MIDDLE[1] + place[1])
        assert answer.distance_m == pytest.approx(expected, abs=1e-6)
        assert (answer.state == "WITHIN") == (expected == 0)
        checked += 1
        inside += expected == 0
    assert 40 < inside < 360


# --- Size ---


def river_like(count):
    """An invented band with bends and uneven banks. "count" includes the closing position."""
    half = count // 2
    steps = [(658300 + 2300 * i / half, i) for i in range(half)]

    def bank(shift):
        return [
            (f"{x:.3f}", f"{6474300 + 600 * math.sin(x / 90) + shift + 3 * math.sin(i * 1.7):.3f}")
            for x, i in steps
        ]

    corners = [*bank(0), *bank(45)[::-1]]
    corners = corners[: count - 1]
    return [*corners, corners[0]]


def test_a_river_like_ring_is_checked_in_time():
    ring = river_like(20_000)
    assert len(ring) == 20_000
    started = time.perf_counter()
    shape = outline([[ring]])
    assert nearest(shape, *MIDDLE).state in ("WITHIN", "NEAREST")
    assert time.perf_counter() - started < 30


def test_long_slanted_edges_side_by_side_are_checked_in_time():
    # Every edge has almost the same envelope, so comparing envelopes alone would not help.
    ring = [(658500, 6473400)]
    for i in range(1, 5000):
        shift = i * Decimal("0.02")
        ends = [(658500 + shift, 6473400 - shift), (660000 + shift, 6474900 - shift)]
        ring += ends if i % 2 else ends[::-1]
    ring += [(660200, 6473300), (658500, 6473200)]
    started = time.perf_counter()
    assert len(outline([[closed(*ring)]]).polygons) == 1
    assert time.perf_counter() - started < 30


def test_the_limit_counts_every_position_of_every_selected_feature():
    ring = river_like(25_000)
    small = [box(659000, 6474000, 659100, 6474100)]  # five positions
    assert len(outline([[ring]], [[river_like(24_995)], small]).polygons) == 3
    with pytest.raises(RiverError) as caught:
        outline([[ring]], [[river_like(24_996)], small])
    assert caught.value.reason == "limit_reached"
    with pytest.raises(RiverError) as caught:
        outline([[river_like(50_001)]])
    assert caught.value.reason == "limit_reached"
