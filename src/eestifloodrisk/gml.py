"""Strict reading of one WFS 2.0 response, and exact geometry. Nothing here uses the network.

A response that differs from what is expected raises SourceError with a reason code. The code is
the only thing passed on: no text, address or position from the response.

Coordinates become whole numbers of 1e-30 m, so no calculation is ever rounded. A position is
always (northing, easting), the official axis order of EPSG:3301.
"""

import re
from collections.abc import Iterator
from decimal import Decimal
from email.message import Message
from itertools import pairwise
from math import isqrt
from typing import NamedTuple
from xml.etree import ElementTree

from eestifloodrisk.decimals import MAX_DECIMALS, parse_decimal
from eestifloodrisk.errors import InputError
from eestifloodrisk.projection import PROJECTED_LIMITS

REASONS = (
    "timeout",
    "connection_failed",
    "redirect",
    "refused_by_source",
    "http_status",
    "response_too_large",
    "wrong_content_type",
    "not_valid_xml",
    "service_exception",
    "unexpected_structure",
    "wrong_coordinate_system",
    "unsupported_geometry",
    "invalid_geometry",
    "limit_reached",
    "incomplete_pages",
    "axis_control_failed",
    "not_requested",
)

WFS = "http://www.opengis.net/wfs/2.0"
GML = "http://www.opengis.net/gml/3.2"
NOT_FOR_FEATURES = ("http://www.opengis.net/wfs", "http://www.opengis.net/gml")  # any version
NIL = "{http://www.w3.org/2001/XMLSchema-instance}nil"
XLINK = "{http://www.w3.org/1999/xlink}"
COORDINATE_SYSTEMS = (
    "urn:ogc:def:crs:EPSG::3301",
    "http://www.opengis.net/def/crs/EPSG/0/3301",
)
MEDIA_TYPES = ("text/xml", "application/xml", "application/gml+xml")
FIELDS = ("aasta", "aruanne", "alus", "toenaosus")

MAX_DEPTH = 32
MAX_POSITIONS = 500_000  # per response
MAX_NUMBER_LENGTH = 40
MAX_FIELD_LENGTH = 500

SCALE = 10**MAX_DECIMALS
EDGE_RANGE = 100 * SCALE  # 100 m
NORTHINGS, EASTINGS = (
    tuple(limit * SCALE for limit in PROJECTED_LIMITS[axis]) for axis in ("northing", "easting")
)

XML_DECLARATION = re.compile(r"<\?xml\s[^>]*?\sencoding\s*=\s*[\"']([^\"']*)[\"']")
FORBIDDEN_MARKUP = re.compile(r"<!(?:DOCTYPE|ENTITY)", re.I)
WHOLE_NUMBER = re.compile(r"[0-9]{1,18}")

Position = tuple[int, int]  # northing, easting
Ring = list[Position]
Box = tuple[int, int, int, int]  # northing low, easting low, northing high, easting high; metres


class SourceError(Exception):
    """The source gave no usable answer. The reason is one of REASONS.

    `received` is how many bytes had already arrived, so that they count towards the run limit.
    """

    def __init__(self, reason: str, received: int = 0):
        if reason not in REASONS:
            raise ValueError("Unknown reason code.")
        super().__init__(reason)
        self.reason = reason
        self.received = received


class Feature(NamedTuple):
    identifier: str | None
    fields: dict[str, str | None]  # every name in FIELDS; None when missing
    polygons: list[list[Ring]]  # in each polygon the exterior ring comes first

    def rings(self) -> Iterator[Ring]:
        return (ring for polygon in self.polygons for ring in polygon)


class Page(NamedTuple):
    matched: int | None  # None when the server says "unknown"
    returned: int
    has_next: bool
    features: list[Feature]


# Reading


class _BoundedTree(ElementTree.TreeBuilder):
    """Builds the element tree, limits its depth and drops the content of unused fields."""

    PROPERTY_DEPTH = 4  # FeatureCollection, member, feature, property

    def __init__(self):
        super().__init__()
        self.depth = 0

    def start(self, tag, attributes):
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise SourceError("limit_reached")
        return super().start(tag, attributes)

    def end(self, tag):
        element = super().end(tag)
        if self.depth == self.PROPERTY_DEPTH and not (
            _split(tag)[1] in FIELDS or _holds_gml(element)
        ):
            element.clear()
        self.depth -= 1
        return element


def _split(tag: str) -> tuple[str, str]:
    """(namespace, local name)"""
    namespace, _, name = tag.rpartition("}")
    return namespace[1:], name


def _holds_gml(element: ElementTree.Element) -> bool:
    """Whether anything inside the element is GML, of any version."""
    return any(
        part is not element and _split(part.tag)[0].startswith(NOT_FOR_FEATURES[1])
        for part in element.iter()
    )


def _parse_xml(content_type: str, body: bytes) -> ElementTree.Element:
    header = Message()
    header["Content-Type"] = content_type
    if header.get_content_type() not in MEDIA_TYPES:
        raise SourceError("wrong_content_type")
    if header.get_content_charset("utf-8") != "utf-8":
        raise SourceError("wrong_content_type")
    try:
        text = body.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise SourceError("not_valid_xml") from None
    declared = XML_DECLARATION.match(text)
    if (
        (declared and declared[1].lower() != "utf-8")
        or FORBIDDEN_MARKUP.search(text)
        or "\0" in text  # UTF-16 passes as UTF-8 with these, and the parser would accept it
    ):
        raise SourceError("not_valid_xml")
    parser = ElementTree.XMLParser(target=_BoundedTree(), encoding="utf-8")
    try:
        parser.feed(body)
        return parser.close()
    except ElementTree.ParseError:
        raise SourceError("not_valid_xml") from None


def _children(element: ElementTree.Element) -> list[ElementTree.Element]:
    """The child elements, where no text may stand between them."""
    children = list(element)
    texts = [element.text, *(child.tail for child in children)]
    if any(text and text.strip() for text in texts):
        raise SourceError("unexpected_structure")
    return children


def read_page(content_type: str, body: bytes, feature_name: str) -> Page:
    """Everything needed from one response, or SourceError if any part of it is not as expected."""
    root = _parse_xml(content_type, body)
    if _split(root.tag)[1] in ("ExceptionReport", "ServiceExceptionReport"):
        raise SourceError("service_exception")
    if root.tag != f"{{{WFS}}}FeatureCollection":
        raise SourceError("unexpected_structure")
    matched, returned = root.get("numberMatched", ""), root.get("numberReturned", "")
    if not WHOLE_NUMBER.fullmatch(returned) or not (
        matched == "unknown" or WHOLE_NUMBER.fullmatch(matched)
    ):
        raise SourceError("unexpected_structure")

    features = []
    positions_left = MAX_POSITIONS
    for child in _children(root):
        if child.tag == f"{{{WFS}}}boundedBy":
            continue
        if child.tag != f"{{{WFS}}}member":  # including truncatedResponse and additionalObjects
            raise SourceError("unexpected_structure")
        members = _children(child)
        if len(members) != 1:
            raise SourceError("unexpected_structure")
        feature = _feature(members[0], feature_name, positions_left)
        positions_left -= sum(map(len, feature.rings()))
        features.append(feature)
    return Page(
        matched=None if matched == "unknown" else int(matched),
        returned=int(returned),
        has_next="next" in root.attrib,
        features=features,
    )


def _feature(element: ElementTree.Element, name: str, positions_left: int) -> Feature:
    namespace, local_name = _split(element.tag)
    if local_name != name or namespace.startswith(NOT_FOR_FEATURES):
        raise SourceError("unexpected_structure")
    fields: dict[str, str | None] = {}
    geometries = []
    for child in _children(element):
        child_namespace, child_name = _split(child.tag)
        if child_name in FIELDS:
            if child_namespace != namespace or child_name in fields:
                raise SourceError("unexpected_structure")
            fields[child_name] = _field(child)
        elif child.tag != f"{{{GML}}}boundedBy" and _holds_gml(child):
            geometries.append(child)
    if len(geometries) != 1:
        raise SourceError("unexpected_structure")
    return Feature(
        identifier=element.get(f"{{{GML}}}id") or None,
        fields={field: fields.get(field) for field in FIELDS},
        polygons=_Geometry(positions_left).read(geometries[0]),
    )


def _field(element: ElementTree.Element) -> str | None:
    """The text exactly as published, or None if it is absent, nil or only whitespace."""
    if len(element):
        raise SourceError("unexpected_structure")
    text = element.text or ""
    if len(text) > MAX_FIELD_LENGTH:
        raise SourceError("limit_reached")
    nil = element.get(NIL, "").strip() in ("true", "1")
    return None if nil or not text.strip() else text


class _Geometry:
    """Reads one geometry property. Only polygons with straight edges are accepted."""

    def __init__(self, positions_left: int):
        self.positions_left = positions_left

    def read(self, geometry_property: ElementTree.Element) -> list[list[Ring]]:
        for part in geometry_property.iter():
            if any(attribute.startswith(XLINK) for attribute in part.attrib):
                raise SourceError("unsupported_geometry")
            if (
                part.get("srsName", COORDINATE_SYSTEMS[0]) not in COORDINATE_SYSTEMS
                or part.get("srsDimension", "2") != "2"
            ):
                raise SourceError("wrong_coordinate_system")
        outer = _children(geometry_property)
        if len(outer) != 1:
            raise SourceError("unexpected_structure")
        kind = self._kind(outer[0], "Polygon", "MultiSurface")
        if "srsName" not in outer[0].attrib:
            raise SourceError("wrong_coordinate_system")
        if kind == "Polygon":
            return [self._polygon(outer[0])]
        polygons = []
        for group in _children(outer[0]):
            single = self._kind(group, "surfaceMember", "surfaceMembers") == "surfaceMember"
            surfaces = _children(group)
            if not surfaces or (single and len(surfaces) != 1):
                raise SourceError("invalid_geometry")
            for surface in surfaces:
                self._kind(surface, "Polygon")
                polygons.append(self._polygon(surface))
        if not polygons:
            raise SourceError("invalid_geometry")
        return polygons

    @staticmethod
    def _kind(element: ElementTree.Element, *accepted: str) -> str:
        """The local name, if it is one of the accepted GML 3.2 elements."""
        namespace, name = _split(element.tag)
        if namespace != GML or name not in accepted:
            raise SourceError("unsupported_geometry")
        return name

    def _polygon(self, element: ElementTree.Element) -> list[Ring]:
        rings: dict[str, list[Ring]] = {"exterior": [], "interior": []}
        for boundary in _children(element):
            role = self._kind(boundary, "exterior", "interior")
            content = _children(boundary)
            if len(content) != 1:
                raise SourceError("invalid_geometry")
            self._kind(content[0], "LinearRing")
            rings[role].append(self._ring(content[0]))
        if len(rings["exterior"]) != 1:
            raise SourceError("invalid_geometry")
        return rings["exterior"] + rings["interior"]

    def _ring(self, element: ElementTree.Element) -> Ring:
        parts = _children(element)
        kinds = [self._kind(part, "posList", "pos") for part in parts]
        if "posList" in kinds and len(kinds) != 1:
            raise SourceError("unsupported_geometry")
        ring: Ring = []
        for part, kind in zip(parts, kinds, strict=True):
            if len(part):
                raise SourceError("unsupported_geometry")
            # Never split further than one number past the limit.
            numbers = (part.text or "").split(None, 2 * self.positions_left)
            if len(numbers) > 2 * self.positions_left:
                raise SourceError("limit_reached")
            if len(numbers) % 2 or (kind == "pos" and len(numbers) != 2):
                raise SourceError("invalid_geometry")
            self.positions_left -= len(numbers) // 2
            values = iter(numbers)
            ring += [
                (_coordinate(northing, NORTHINGS), _coordinate(easting, EASTINGS))
                for northing, easting in zip(values, values, strict=True)
            ]
        if len(ring) < 4 or ring[0] != ring[-1] or not _doubled_area(ring):
            raise SourceError("invalid_geometry")
        return ring


def _coordinate(text: str, limits: tuple[int, int]) -> int:
    if len(text) > MAX_NUMBER_LENGTH:
        raise SourceError("limit_reached")
    try:
        value = scaled(parse_decimal(text))
    except InputError:
        raise SourceError("invalid_geometry") from None
    if not limits[0] <= value <= limits[1]:  # also catches swapped axes
        raise SourceError("wrong_coordinate_system")
    return value


# Exact geometry


def scaled(value: Decimal) -> int:
    """Metres as a whole number of 1e-30 m. Exact for at most 30 decimals."""
    numerator, denominator = value.as_integer_ratio()
    return numerator * (SCALE // denominator)


def _doubled_area(ring: Ring) -> int:
    """Twice the signed area. Measured from the first corner to keep the numbers small."""
    north, east = ring[0]
    return sum(
        (n1 - north) * (e2 - east) - (e1 - east) * (n2 - north)
        for (n1, e1), (n2, e2) in pairwise(ring)
    )


def _edges_from(ring: Ring, point: Position) -> Iterator[tuple[int, int, int, int]]:
    """Both ends of every edge, measured from the point."""
    north, east = point
    n1, e1 = ring[0][0] - north, ring[0][1] - east
    for n, e in ring:  # the first edge has no length, which is harmless
        n2, e2 = n - north, e - east
        yield n1, e1, n2, e2
        n1, e1 = n2, e2


def _side(ring: Ring, point: Position) -> tuple[bool, bool]:
    """(strictly inside the ring, exactly on it)"""
    inside = False
    for n1, e1, n2, e2 in _edges_from(ring, point):
        crosses = (n1 > 0) != (n2 > 0)
        if not crosses and n1 and n2:  # the whole edge is north or south of the point
            continue
        turn = n1 * e2 - e1 * n2
        if turn == 0 and n1 * n2 <= 0 and e1 * e2 <= 0:
            return False, True
        if crosses and (turn < 0) == (n2 > n1):  # the edge passes east of the point
            inside = not inside
    return inside, False


def contains(feature: Feature, point: Position) -> tuple[bool, bool]:
    """(in the area, exactly on an edge). A point on any edge, also of a hole, is in the area."""
    found = on_edge = False
    for polygon in feature.polygons:
        sides = [_side(ring, point) for ring in polygon]
        on_edge |= any(on_ring for _, on_ring in sides)
        found |= sides[0][0] and not any(inside for inside, _ in sides[1:])
    return found or on_edge, on_edge


def touches(feature: Feature, box: Box) -> bool:
    """Whether the envelope of the feature touches the box."""
    positions = [position for ring in feature.rings() for position in ring]
    for axis in (0, 1):
        values = [position[axis] for position in positions]
        if max(values) < box[axis] * SCALE or min(values) > box[axis + 2] * SCALE:
            return False
    return True


def edge_distance(features: list[Feature], point: Position) -> float | None:
    """Metres to the nearest edge, rounded to 0.01 m, or None if none is within 100 m."""
    squared, divisor = EDGE_RANGE**2, 1  # the smallest squared distance so far, as a fraction
    found = False
    for feature in features:
        for ring in feature.rings():
            for n1, e1, n2, e2 in _edges_from(ring, point):
                if (
                    min(n1, n2) > EDGE_RANGE
                    or max(n1, n2) < -EDGE_RANGE
                    or min(e1, e2) > EDGE_RANGE
                    or max(e1, e2) < -EDGE_RANGE
                ):
                    continue
                north, east = n2 - n1, e2 - e1
                length = north**2 + east**2
                along = -(n1 * north + e1 * east)
                if along <= 0:
                    candidate, over = n1**2 + e1**2, 1
                elif along >= length:
                    candidate, over = n2**2 + e2**2, 1
                else:
                    candidate, over = (n1 * e2 - e1 * n2) ** 2, length
                if candidate * divisor <= squared * over:
                    squared, divisor, found = candidate, over, True
    if not found:
        return None
    # Whole centimetres, halves rounded up, from the exact square.
    doubled_centimetres = isqrt(4 * squared * 100**2 // (divisor * SCALE**2))
    return (doubled_centimetres + 1) // 2 / 100
