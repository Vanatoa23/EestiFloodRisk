"""How far a place in the pilot square is from the mapped outline of the Emajõgi.

This is a distance on a map. It says nothing about water on any date or about flooding.

The outline is one local extract from the Estonian Topographic Database. It is checked against
its manifest on every run and is never in this repository. A file or shape that is not exactly
as expected is refused. Every comparison is exact: positions are whole numbers of a tiny unit.
"""

import hashlib
import json
import math
import re
import unicodedata
from collections.abc import Iterable, Iterator
from decimal import Decimal
from fractions import Fraction
from itertools import groupby, islice, pairwise, zip_longest
from pathlib import Path
from typing import NamedTuple
from xml.etree import ElementTree

from eestifloodrisk.decimals import MAX_DECIMALS, parse_decimal, plain
from eestifloodrisk.errors import InputError
from eestifloodrisk.manifest import MAY_NOT_APPLY, PERMISSIONS, REQUIRED
from eestifloodrisk.pilot import EAST, NORTH, SOUTH, WEST, pilot_coverage
from eestifloodrisk.projection import PROJECTED_LIMITS, Number, to_projected

MESSAGES = {
    "position_unusable": "The longitude and latitude are not usable. "
    "Give both in decimal degrees, longitude first.",
    "outside_pilot": "The place is outside the pilot area.",
    "manifest_unreadable": "The manifest file cannot be read.",
    "manifest_invalid": "The manifest is incomplete or does not describe the expected extract.",
    "file_unreadable": "The outline file cannot be read.",
    "file_changed": "The outline file does not match its manifest.",
    "limit_reached": "The outline file is larger or more complex than this program accepts.",
    "not_valid_xml": "The outline file is not acceptable XML.",
    "unexpected_structure": "The outline file is not built as expected.",
    "wrong_coordinate_system": "The outline is not in the expected coordinate system.",
    "unsupported_geometry": "The river outline uses a kind of shape this program does not read.",
    "invalid_geometry": "The river outline is not a valid shape.",
    "river_not_found": "The outline file contains no water body named Emajõgi.",
    "river_code_conflict": "The parts named Emajõgi do not carry one common river code.",
    "not_matching_query": "The river outline does not touch the area the file should cover.",
}

LICENCE = "https://geoportaal.maaruum.ee/opendata-licence"
ATTRIBUTION = (
    "Estonian Topographic Database (ETAK), Republic of Estonia Land and Spatial Development "
    "Board, extracted 24 December 2026"
)
FIXED_VALUES = {
    "data_kind": "official_extract",
    "crs": "EPSG:3301",
    "units": "m",
    "retrieved_at": "2026-12-24",
    "edition": "unknown",
    "licence_url": LICENCE,
    "attribution": ATTRIBUTION,
}
QUERY = {
    "service": "WFS",
    "version": "2.0.0",
    "request": "GetFeature",
    "typenames": "etak:e_203_vooluveekogu_a",
    "bbox_northing_easting": [SOUTH, WEST, NORTH, EAST],
    "count": 1000,
}
MANIFEST_KEYS = {*REQUIRED, "data_kind", "permissions", "query", "file", "bytes", "sha256"}

MAX_MANIFEST_BYTES = 100_000
MAX_FILE_BYTES = 10_000_000
MAX_DEPTH = 32
MAX_FEATURES = 1000
MAX_TEXT = 500  # characters of a name or a river code
MAX_POSITIONS = 50_000
MAX_NUMBER_LENGTH = 40

BYTE_ORDER_MARK = b"\xef\xbb\xbf"
DECLARED_ENCODING = re.compile(r"<\?xml\s[^>]*?\bencoding\s*=\s*[\"']([^\"']*)")
FORBIDDEN_MARKUP = re.compile(r"\0|<!(?:DOCTYPE|ENTITY)", re.IGNORECASE)
WHOLE_NUMBER = re.compile(r"[0-9]{1,30}")
XML_WORD = re.compile(r"[^ \t\r\n]+")

WFS = "{http://www.opengis.net/wfs/2.0}"
ETAK = "{ee.maaamet.etak}"
GML = "{http://www.opengis.net/gml/3.2}"
XLINK = "{http://www.w3.org/1999/xlink}"
NIL = "{http://www.w3.org/2001/XMLSchema-instance}nil"
INCOMPLETE_MARKS = {f"{WFS}truncatedResponse", f"{WFS}additionalObjects"}
SRS_NAMES = {
    "urn:ogc:def:crs:EPSG::3301",
    "http://www.opengis.net/def/crs/EPSG/0/3301",
}

OTHER_RIVER = re.compile(r"(?<!\w)väike[ -]*emajõgi(?!\w)")
RIVER = re.compile(r"(?<!\w)emajõgi(?!\w)")

# Positions are whole numbers of 1/UNIT metre. No accepted number has more decimals than this.
UNIT = 10**MAX_DECIMALS

Element = ElementTree.Element
Point = tuple[int, int]  # easting, northing
Ring = tuple[Point, ...]  # the first corner is not repeated at the end
Polygon = tuple[Ring, ...]  # the exterior ring, then the holes


class RiverError(InputError):
    """No distance can be given. The message is fixed, so it cannot reveal any input."""

    def __init__(self, reason: str):
        super().__init__(MESSAGES[reason])
        self.reason = reason


class Outline(NamedTuple):
    polygons: tuple[Polygon, ...]  # internal
    complete: bool


class Answer(NamedTuple):
    state: str  # WITHIN, NEAREST or AT_MOST
    shown_m: int  # 0 for WITHIN and for "less than 1"
    distance_m: float  # not rounded; only for checking the calculation
    complete: bool


# --- Manifest and files ---


def _read(path: Path, limit: int, reason: str) -> bytes:
    """At most one byte over the limit, which is enough to notice a file that is too large."""
    try:
        with path.open("rb") as file:
            return file.read(limit + 1)
    except (OSError, ValueError):  # ValueError: a name that no file can have
        raise RiverError(reason) from None


def _without_repeats(pairs: list[tuple]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("repeated key")
    return result


def _is_text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_given(field: str, value) -> bool:
    if field in MAY_NOT_APPLY and isinstance(value, dict):
        return set(value) == {"not_applicable"} and _is_text(value["not_applicable"])
    return _is_text(value)


def _is_plain_file_name(name) -> bool:
    return (
        _is_text(name)
        and name not in (".", "..")
        # Cc is a control character and Cs is half a character, which no file name can hold.
        and not any(c in "/\\:" or unicodedata.category(c) in ("Cc", "Cs") for c in name)
    )


def _is_expected(manifest) -> bool:
    if not isinstance(manifest, dict) or set(manifest) != MANIFEST_KEYS:
        return False
    permissions, size, digest = (manifest[key] for key in ("permissions", "bytes", "sha256"))
    return (
        all(_is_given(field, manifest[field]) for field in REQUIRED)
        and all(manifest[key] == value for key, value in FIXED_VALUES.items())
        and isinstance(permissions, dict)
        and set(permissions) == set(PERMISSIONS)
        and all(type(value) is bool for value in permissions.values())
        and permissions["use_locally"]
        # As text, because Python counts 1000, 1000.0 and True as equal to other numbers.
        and json.dumps(manifest["query"], sort_keys=True) == json.dumps(QUERY, sort_keys=True)
        and _is_plain_file_name(manifest["file"])
        and type(size) is int
        and 1 <= size <= MAX_FILE_BYTES
        and isinstance(digest, str)
        and re.fullmatch(r"[0-9a-f]{64}", digest) is not None
    )


def _read_manifest(path: Path) -> dict:
    data = _read(path, MAX_MANIFEST_BYTES, "manifest_unreadable")
    if len(data) > MAX_MANIFEST_BYTES:
        raise RiverError("manifest_invalid")
    try:
        manifest = json.loads(data.decode("utf-8"), object_pairs_hook=_without_repeats)
        expected = _is_expected(manifest)
    except (ValueError, RecursionError):
        expected = False
    if not expected:
        raise RiverError("manifest_invalid")
    return manifest


def load_outline(manifest: Path) -> Outline:
    """The outline that the manifest describes. The checked bytes are the ones that are used."""
    expected = _read_manifest(manifest)
    data = _read(manifest.parent / expected["file"], MAX_FILE_BYTES, "file_unreadable")
    if len(data) > MAX_FILE_BYTES:
        raise RiverError("limit_reached")
    if len(data) != expected["bytes"] or hashlib.sha256(data).hexdigest() != expected["sha256"]:
        raise RiverError("file_changed")
    return read_outline(data)


# --- XML: the collection and its features ---


class _LimitedBuilder(ElementTree.TreeBuilder):
    depth = 0

    def start(self, tag, attributes):
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise RiverError("limit_reached")
        return super().start(tag, attributes)

    def end(self, tag):
        self.depth -= 1
        return super().end(tag)


def _parse(data: bytes) -> Element:
    data = data.removeprefix(BYTE_ORDER_MARK)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise RiverError("not_valid_xml") from None
    declared = DECLARED_ENCODING.match(text)
    if (
        text.startswith("\ufeff")  # a second byte order mark
        or FORBIDDEN_MARKUP.search(text)
        or (declared and declared[1].lower() != "utf-8")
    ):
        raise RiverError("not_valid_xml")
    parser = ElementTree.XMLParser(target=_LimitedBuilder(), encoding="utf-8")
    try:
        parser.feed(data)
        return parser.close()
    except ElementTree.ParseError:
        raise RiverError("not_valid_xml") from None


def _children(element: Element) -> list[Element]:
    """The children of an element that must not hold text of its own."""
    if any(text and text.strip() for text in (element.text, *(child.tail for child in element))):
        raise RiverError("unexpected_structure")
    return list(element)


def _features(root: Element) -> list[Element]:
    if root.tag != f"{WFS}FeatureCollection":
        raise RiverError("unexpected_structure")
    features = []
    marks = 0
    for child in _children(root):
        if child.tag == f"{WFS}member":
            features += (content := _children(child))
            if len(content) != 1 or content[0].tag != f"{ETAK}e_203_vooluveekogu_a":
                raise RiverError("unexpected_structure")
        elif child.tag in INCOMPLETE_MARKS:
            marks += 1
        elif child.tag != f"{WFS}boundedBy":
            raise RiverError("unexpected_structure")
    if marks != sum(element.tag in INCOMPLETE_MARKS for element in root.iter()):
        raise RiverError("unexpected_structure")  # also somewhere below a child of the root
    return features


def _is_complete(root: Element, returned: int) -> bool:
    """Whether the file says that it holds everything the query matched."""
    shown, matched = root.get("numberReturned", ""), root.get("numberMatched", "")
    if (
        not WHOLE_NUMBER.fullmatch(shown)
        or int(shown) != returned
        or returned > MAX_FEATURES
        or not (matched == "unknown" or WHOLE_NUMBER.fullmatch(matched))
        or (matched != "unknown" and int(matched) < returned)
    ):
        raise RiverError("unexpected_structure")
    return (
        matched != "unknown"
        and int(matched) == returned
        and "next" not in root.attrib
        and not any(child.tag in INCOMPLETE_MARKS for child in root)
    )


def _text(feature: Element, name: str) -> str:
    """The text of an attribute of the map object. Absent, nil and blank all give ""."""
    found = feature.findall(ETAK + name)
    if not found:
        return ""
    text = found[0].text or ""
    if len(found) > 1 or len(found[0]) or len(text) > MAX_TEXT:
        raise RiverError("unexpected_structure")
    return "" if found[0].get(NIL, "").strip() in ("true", "1") else text.strip()


def _is_river(name: str) -> bool:
    name = re.sub(r"\s+", " ", unicodedata.normalize("NFC", name).casefold())
    return not OTHER_RIVER.search(name) and RIVER.search(name) is not None


def _selected(features: list[Element]) -> list[Element]:
    described = []
    for feature in features:
        _children(feature)
        described.append((feature, _text(feature, "nimetus"), _text(feature, "kkr_kood")))
    river = [(feature, code) for feature, name, code in described if _is_river(name)]
    if not river:
        raise RiverError("river_not_found")
    if len({code for _, code in river if code}) > 1:
        raise RiverError("river_code_conflict")
    return [feature for feature, _ in river]


# --- XML: the shape of a selected feature ---


def _geometry(feature: Element) -> Element:
    if any(key.startswith(XLINK) for element in feature.iter() for key in element.attrib):
        raise RiverError("unsupported_geometry")
    holders = [
        child
        for child in feature
        if child.tag != f"{GML}boundedBy"
        and any(
            element.tag.startswith(GML) and not element.tag.startswith(f"{GML}Time")
            for part in child
            for element in part.iter()
        )
    ]
    if len(holders) != 1 or len(_children(holders[0])) != 1:
        raise RiverError("unexpected_structure")
    geometry = holders[0][0]
    if not geometry.tag.startswith(GML):
        raise RiverError("unexpected_structure")
    for element in geometry.iter():
        name = element.get("srsName")
        missing = name is None and element is geometry
        if missing or name not in {None, *SRS_NAMES} or element.get("srsDimension", "2") != "2":
            raise RiverError("wrong_coordinate_system")
    return geometry


def _parts(element: Element, *names: str) -> list[Element]:
    """The children of a part of the geometry, which may only have these names."""
    children = _children(element)
    if any(child.tag not in {GML + name for name in names} for child in children):
        raise RiverError("unsupported_geometry")
    return children


def _only_part(element: Element, *names: str) -> Element:
    children = _parts(element, *names)
    if len(children) != 1:
        raise RiverError("unsupported_geometry")
    return children[0]


def _polygon_elements(geometry: Element) -> list[Element]:
    if geometry.tag == f"{GML}Polygon":
        return [geometry]
    if geometry.tag != f"{GML}MultiSurface":
        raise RiverError("unsupported_geometry")
    polygons = []
    for member in _parts(geometry, "surfaceMember", "surfaceMembers"):
        single = member.tag == f"{GML}surfaceMember"
        polygons += [_only_part(member, "Polygon")] if single else _parts(member, "Polygon")
    if not polygons:
        raise RiverError("invalid_geometry")
    return polygons


def _ring_elements(polygon: Element) -> list[Element]:
    """The LinearRing elements, the exterior one first."""
    borders = _parts(polygon, "exterior", "interior")
    borders.sort(key=lambda border: border.tag != f"{GML}exterior")
    if [border.tag for border in borders].count(f"{GML}exterior") != 1:
        raise RiverError("unsupported_geometry")
    return [_only_part(border, "LinearRing") for border in borders]


def _words(text: str) -> list[str]:
    """The numbers as written, but never many more than could be accepted."""
    return [found[0] for found in islice(XML_WORD.finditer(text), 2 * MAX_POSITIONS + 1)]


def _written_positions(ring: Element) -> list[tuple[str, str]]:
    """The positions as written, northing first."""
    parts = _parts(ring, "posList", "pos")
    if any(len(part) for part in parts):
        raise RiverError("unsupported_geometry")
    words = [_words(part.text or "") for part in parts]
    if any(part.tag == f"{GML}posList" for part in parts):
        if len(parts) != 1:
            raise RiverError("unsupported_geometry")
        # A number without a partner is paired with "", which is refused as a number.
        return list(zip_longest(words[0][::2], words[0][1::2], fillvalue=""))
    if any(len(numbers) > 2 for numbers in words):
        raise RiverError("wrong_coordinate_system")  # a position with a height
    if any(len(numbers) < 2 for numbers in words):
        raise RiverError("invalid_geometry")
    return [(northing, easting) for northing, easting in words]


def _written_shapes(features: list[Element]) -> list[list[list[list[tuple[str, str]]]]]:
    """For each feature its polygons, their rings and positions. Counted before any are used."""
    shapes = []
    total = 0
    for feature in features:
        shapes.append([])
        for polygon in _polygon_elements(_geometry(feature)):
            shapes[-1].append([])
            for ring in _ring_elements(polygon):
                shapes[-1][-1].append(_written_positions(ring))
                total += len(shapes[-1][-1][-1])
                if total > MAX_POSITIONS:
                    raise RiverError("limit_reached")
    return shapes


def _units(text: str, axis: str) -> int:
    if len(text) > MAX_NUMBER_LENGTH:
        raise RiverError("limit_reached")
    try:
        numerator, denominator = parse_decimal(text).as_integer_ratio()
    except InputError:
        raise RiverError("invalid_geometry") from None
    value = numerator * (UNIT // denominator)
    low, high = PROJECTED_LIMITS[axis]
    if not low * UNIT <= value <= high * UNIT:
        raise RiverError("wrong_coordinate_system")
    return value


def _ring(written: Iterable[tuple[str, str]]) -> Ring:
    points = [
        (_units(easting, "easting"), _units(northing, "northing")) for northing, easting in written
    ]
    if not points or points[0] != points[-1]:
        raise RiverError("invalid_geometry")
    corners = [point for point, _ in groupby(points)]
    if len(corners) < 4:
        raise RiverError("invalid_geometry")
    return tuple(corners[:-1])


def _touches_query_box(polygons: list[Polygon]) -> bool:
    eastings, northings = zip(*(point for rings in polygons for point in rings[0]), strict=True)
    return (
        min(eastings) <= EAST * UNIT
        and max(eastings) >= WEST * UNIT
        and min(northings) <= NORTH * UNIT
        and max(northings) >= SOUTH * UNIT
    )


def read_outline(data: bytes) -> Outline:
    root = _parse(data)
    features = _features(root)
    complete = _is_complete(root, len(features))
    polygons = []
    for shape in _written_shapes(_selected(features)):
        parts = [tuple(_ring(ring) for ring in rings) for rings in shape]
        for rings in parts:
            _check_rings(rings)
        if not _touches_query_box(parts):
            raise RiverError("not_matching_query")
        polygons += parts
    return Outline(tuple(polygons), complete)


# --- Exact geometry ---


class _Edge(NamedTuple):
    left: Point  # the smaller end, by easting and then by northing
    right: Point
    ring: int
    inside_above: bool  # whether the inside of its ring is on its upper side


def _edges(ring: Ring) -> Iterator[tuple[Point, Point]]:
    return pairwise((*ring, ring[0]))


def _turn(start: Point, end: Point, point: Point) -> int:
    """Above 0 if the point is to the left of the line, below 0 to the right, 0 on it."""
    return (end[0] - start[0]) * (point[1] - start[1]) - (end[1] - start[1]) * (point[0] - start[0])


def _doubled_area(ring: Ring) -> int:
    """Above 0 if the corners run counter-clockwise."""
    return sum(a[0] * b[1] - a[1] * b[0] for a, b in _edges(ring))


def _clash(first: _Edge, second: _Edge) -> bool:
    """Whether two edges that the sweep line cuts at once share a point other than a corner."""
    if first.left == second.left or first.right == second.right:
        return False  # neighbours in a ring; if they also overlap, a corner lies on an edge
    a, b, c, d = first.left, first.right, second.left, second.right

    def apart(one: int, other: int) -> bool:
        return (one > 0 and other > 0) or (one < 0 and other < 0)

    return not apart(_turn(a, b, c), _turn(a, b, d)) and not apart(_turn(c, d, a), _turn(c, d, b))


def _directions(rings: Polygon) -> list[bool]:
    """Whether the corners of each ring run counter-clockwise."""
    areas = [_doubled_area(ring) for ring in rings]
    if 0 in areas:
        raise RiverError("invalid_geometry")
    return [area > 0 for area in areas]


def _neighbours(rings: Polygon) -> dict[Point, tuple[int, Point, Point]]:
    """For each corner its ring, the corner before it and the corner after it."""
    corners = {}
    for number, ring in enumerate(rings):
        for index, corner in enumerate(ring):
            if corner in corners:  # a ring returns to a corner, or two rings touch
                raise RiverError("invalid_geometry")
            corners[corner] = number, ring[index - 1], ring[(index + 1) % len(ring)]
    return corners


def _edges_through(cut: list[_Edge], corner: Point) -> tuple[int, int]:
    """The slice of "cut" whose edges hold this corner. The edges below it come before that."""
    low, high = 0, len(cut)
    while low < high:
        middle = (low + high) // 2
        if _turn(cut[middle].left, cut[middle].right, corner) > 0:
            low = middle + 1
        else:
            high = middle
    top = low
    while top < len(cut) and _turn(cut[top].left, cut[top].right, corner) == 0:
        top += 1
    return low, top


def _check_rings(rings: Polygon) -> None:
    """Refuse a polygon unless its rings are simple, share no point, and nest correctly.

    A line sweeps over all corners from west to east (Shamos and Hoey, 1976), and from south to
    north where eastings are equal. "cut" holds the edges it cuts, from lowest to highest. Just
    before the first place where two edges meet they are neighbours in "cut", so testing every
    pair when it becomes neighbours finds it. This needs about n log n steps.
    """
    anticlockwise = _directions(rings)
    corners = _neighbours(rings)
    cut: list[_Edge] = []
    around: dict[int, int | None] = {}  # for each ring, the ring directly around it
    for corner in sorted(corners):
        number, before, after = corners[corner]
        low, top = _edges_through(cut, corner)
        ending = (before < corner) + (after < corner)
        if top - low != ending or any(edge.right != corner for edge in cut[low:top]):
            raise RiverError("invalid_geometry")  # this corner lies on another edge

        if number not in around:  # the first corner of a ring: the edge below tells where it is
            below = cut[low - 1] if low else None
            if below is None:
                around[number] = None
            else:
                around[number] = below.ring if below.inside_above else around[below.ring]

        starting = []
        for other, forward in ((before, False), (after, True)):
            if other > corner:
                inside_above = forward == anticlockwise[number]
                starting.append(_Edge(corner, other, number, inside_above))
        if len(starting) == 2:
            turn = _turn(corner, starting[0].right, starting[1].right)
            if turn == 0:  # a spike
                raise RiverError("invalid_geometry")
            if turn < 0:
                starting.reverse()
        cut[low:top] = starting
        for lower in {low - 1, low + len(starting) - 1}:
            if 0 <= lower < len(cut) - 1 and _clash(cut[lower], cut[lower + 1]):
                raise RiverError("invalid_geometry")

    if any(around[hole] != 0 for hole in range(1, len(rings))):
        raise RiverError("invalid_geometry")


def _squared_distance(point: Point, start: Point, end: Point) -> tuple[int, int]:
    """Squared distance from a point to an edge, as numerator and denominator."""
    along = end[0] - start[0], end[1] - start[1]
    away = point[0] - start[0], point[1] - start[1]
    length = along[0] ** 2 + along[1] ** 2
    share = away[0] * along[0] + away[1] * along[1]
    if share <= 0:
        return away[0] ** 2 + away[1] ** 2, 1
    if share >= length:
        return (point[0] - end[0]) ** 2 + (point[1] - end[1]) ** 2, 1
    return _turn(start, end, point) ** 2, length


def _is_inside(point: Point, rings: Polygon) -> bool:
    """Whether a point that is on no edge is in the polygon and in none of its holes."""
    inside = False
    for ring in rings:
        for start, end in _edges(ring):
            upward = end[1] > point[1]
            if (start[1] > point[1]) != upward and (_turn(start, end, point) > 0) == upward:
                inside = not inside
    return inside


# --- Answer ---


def _place(easting: Number, northing: Number) -> tuple[Fraction, Fraction]:
    """The exact position, if it is usable and in the pilot square."""
    for value in (easting, northing):
        if isinstance(value, Decimal):
            usable = value.is_finite() and -MAX_DECIMALS <= value.as_tuple().exponent <= 9
        elif isinstance(value, float):
            usable = math.isfinite(value)
        else:
            usable = isinstance(value, int) and not isinstance(value, bool)
        if not usable:
            raise RiverError("position_unusable")
    try:
        inside, _ = pilot_coverage(easting, northing)
    except InputError:  # a whole number too large for a float, so far outside
        inside = False
    if not inside:
        raise RiverError("outside_pilot")
    return Fraction(easting), Fraction(northing)


def _distance_squared(outline: Outline, east: Fraction, north: Fraction) -> Fraction:
    """Exact squared distance in square metres. 0 inside the river or on an edge of it."""
    # A float can have more binary digits than UNIT holds, so make the unit finer if needed.
    finer = math.lcm((east * UNIT).denominator, (north * UNIT).denominator)
    scale = UNIT * finer
    point = int(east * scale), int(north * scale)
    best = None
    for rings in outline.polygons:
        if finer != 1:
            rings = tuple(tuple((x * finer, y * finer) for x, y in ring) for ring in rings)
        for ring in rings:
            for start, end in _edges(ring):
                found = _squared_distance(point, start, end)
                if best is None or found[0] * best[1] < best[0] * found[1]:
                    best = found
        if best[0] == 0 or _is_inside(point, rings):
            return Fraction(0)
    return Fraction(best[0], best[1] * scale**2)


def nearest(outline: Outline, easting: Number, northing: Number) -> Answer:
    """Distance to the outline, and whether a part that is not in the file could be nearer."""
    east, north = _place(easting, northing)
    squared = _distance_squared(outline, east, north)
    if squared == 0:
        return Answer("WITHIN", 0, 0.0, outline.complete)
    distance = math.sqrt(squared.numerator / squared.denominator)
    to_side = min(east - WEST, EAST - east, north - SOUTH, NORTH - north)
    if outline.complete and squared <= to_side**2:
        # Halves up: the whole part of d + 1/2 is the whole part of (whole part of 2d + 1) / 2.
        rounded = (math.isqrt(math.floor(4 * squared)) + 1) // 2
        return Answer("NEAREST", rounded, distance, True)
    rounded_up = math.isqrt(math.ceil(squared) - 1) + 1
    return Answer("AT_MOST", rounded_up, distance, outline.complete)


def _distance_line(answer: Answer) -> str:
    if answer.state == "WITHIN":
        return "Distance: 0 m. The place is inside or on the mapped river outline."
    if answer.state == "NEAREST":
        shown = answer.shown_m or "less than 1"
        return f"Distance: {shown} m to the nearest part of the mapped river outline."
    place = "lie outside" if answer.complete else "be missing from"
    return f"Distance: at most {answer.shown_m} m. A nearer part may {place} the extract."


def river_report(longitude: Decimal, latitude: Decimal, manifest: Path) -> str:
    """The whole answer as text. No file is opened for a place outside the pilot square."""
    try:
        place = to_projected(longitude, latitude)
    except (InputError, ArithmeticError):
        raise RiverError("position_unusable") from None
    _place(*place)
    answer = nearest(load_outline(manifest), *place)
    return (
        f"longitude {plain(longitude)}, latitude {plain(latitude)} (WGS 84, decimal degrees)\n"
        f"easting {place.easting:.2f} m, northing {place.northing:.2f} m (EPSG:3301, L-EST97)\n"
        "River: Emajõgi, as mapped in the Estonian Topographic Database\n"
        f"{_distance_line(answer)}\n"
        "This is a distance on a map. It says nothing about water on any date or about flooding.\n"
        "Only map shapes named Emajõgi are used. Other water is ignored.\n"
        "The accuracy of the outline is not known. "
        "The position is accurate to about 1 m at best.\n"
        "The shapes were edited in 2025 and 2026. Development use only.\n"
        f"Source: {ATTRIBUTION}\n"
        f"Licence: {LICENCE}\n"
    )
