"""What the river command accepts as a manifest and as an outline file. All data is invented."""

import hashlib
import json
from pathlib import Path

import pytest

from eestifloodrisk.manifest import MAY_NOT_APPLY, REQUIRED
from eestifloodrisk.river import MESSAGES, RiverError, load_outline, nearest, read_outline

SRS = 'srsName="urn:ogc:def:crs:EPSG::3301"'
SQUARE = "6474000 659000 6474000 659400 6474200 659400 6474200 659000 6474000 659000"
FAR = "6480000 659000 6480000 659400 6480200 659400 6480200 659000 6480000 659000"
OPEN = "6474000 659000 6474000 659400 6474200 659400 6474200 659000"


def ring(positions=SQUARE):
    return f"<gml:LinearRing><gml:posList>{positions}</gml:posList></gml:LinearRing>"


def polygon(positions=SQUARE, attributes=SRS):
    return f"<gml:Polygon {attributes}><gml:exterior>{ring(positions)}</gml:exterior></gml:Polygon>"


def feature(name="Emajõgi", code="VEE0000001", shape=None, more="", attributes=""):
    """None leaves an attribute out."""
    text = "" if name is None else f"<etak:nimetus>{name}</etak:nimetus>"
    text += "" if code is None else f"<etak:kkr_kood>{code}</etak:kkr_kood>"
    text += f"<etak:shape>{polygon() if shape is None else shape}</etak:shape>{more}"
    return (
        f"<wfs:member><etak:e_203_vooluveekogu_a {attributes}>{text}"
        "</etak:e_203_vooluveekogu_a></wfs:member>"
    )


def collection(*members, matched=None, returned=None, attributes="", more="", start=""):
    count = len(members)
    return (
        f'{start}<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs/2.0" '
        'xmlns:gml="http://www.opengis.net/gml/3.2" xmlns:etak="ee.maaamet.etak" '
        'xmlns:xlink="http://www.w3.org/1999/xlink" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        f'numberMatched="{count if matched is None else matched}" '
        f'numberReturned="{count if returned is None else returned}" {attributes}>'
        f"{''.join(members)}{more}</wfs:FeatureCollection>"
    )


def read(text):
    return read_outline(text.encode("utf-8"))


def reason(text):
    with pytest.raises(RiverError) as caught:
        read_outline(text if isinstance(text, bytes) else text.encode("utf-8"))
    assert str(caught.value) == MESSAGES[caught.value.reason]
    return caught.value.reason


# --- XML ---


def test_ordinary_file():
    outline = read(collection(feature()))
    assert outline.complete is True
    assert len(outline.polygons) == 1


@pytest.mark.parametrize(
    "start",
    [
        "\ufeff",
        '<?xml version="1.0"?>',
        '<?xml version="1.0" encoding="UTF-8"?>\n',
        "\ufeff<?xml version='1.0' encoding='utf-8' standalone='yes'?>",
        "<!-- a comment -->",
    ],
)
def test_accepted_starts(start):
    assert read(collection(feature(), start=start)) == read(collection(feature()))


@pytest.mark.parametrize(
    "text",
    [
        "",
        "plain text",
        collection(feature())[:-1],
        collection(feature()) + "<more/>",
        collection(feature("&undefined;")),
        collection(feature("Emajõgi\0")),
        collection(feature(), start="\ufeff\ufeff"),
        collection(feature(), start="<!DOCTYPE x>"),
        collection(feature(), start='<!doctype x [<!entity a "b">]>'),
        collection(feature(more="<!-- <!EnTiTy -->")),
        collection(feature(), start='<?xml version="1.0" encoding="ISO-8859-1"?>'),
        collection(feature(), start="<?xml version='1.0'  encoding = 'us-ascii'?>"),
        collection(feature(), start="\ufeff<?xml version='1.0' encoding='utf-16'?>"),
        collection(feature()).encode("latin-1"),
        collection(feature()).encode("utf-16"),
        collection(feature()).encode("utf-8").replace("õ".encode(), b"\xed\xa0\x80"),
    ],
)
def test_text_that_is_not_acceptable_xml(text):
    assert reason(text) == "not_valid_xml"


def test_depth_limit():
    def nested(depth):  # the property is at depth 4
        return "<etak:a>" * (depth - 3) + "</etak:a>" * (depth - 3)

    assert read(collection(feature(more=nested(32)))).complete
    assert reason(collection(feature(more=nested(33)))) == "limit_reached"
    assert reason("<a>" * 100_000 + "</a>" * 100_000) == "limit_reached"


# --- Collection ---

EXCEPTION = (
    '<ows:ExceptionReport xmlns:ows="http://www.opengis.net/ows/1.1" version="2.0.0">'
    '<ows:Exception exceptionCode="NoApplicableCode"/></ows:ExceptionReport>'
)


@pytest.mark.parametrize(
    "text",
    [
        EXCEPTION,
        collection(feature()).replace("wfs/2.0", "wfs"),
        collection(feature()).replace("ee.maaamet.etak", "ee.maaamet"),
        collection(feature()).replace("e_203_vooluveekogu_a", "e_202_seisuveekogu_a"),
        collection(feature(), more="<wfs:other/>"),
        collection(feature(), more="<etak:e_203_vooluveekogu_a/>"),
        collection(feature(), more="stray text"),
        collection(feature(), "<wfs:member/>"),
        collection(feature().replace("</wfs:member>", "<etak:e_203_vooluveekogu_a/></wfs:member>")),
        collection(feature(more="<etak:nimetus>Emajõgi</etak:nimetus>")),
        collection(feature(more="<etak:kkr_kood/>")),
        collection(feature("<etak:part>Emajõgi</etak:part>")),
        collection(feature("Emajõgi" + " " * 494)),
        collection(feature(code="1" * 501)),
        # The same rules hold for water bodies that are not selected.
        collection(feature(), feature("Muu oja", more="<etak:nimetus>Muu</etak:nimetus>")),
        collection(feature(), feature("Muu oja", code="1" * 501)),
        # These two may stand only directly below the root.
        collection(feature(more="<wfs:truncatedResponse/>")),
        collection(feature(), more="<wfs:boundedBy><wfs:additionalObjects/></wfs:boundedBy>"),
    ],
)
def test_other_structure_is_refused(text):
    assert reason(text) == "unexpected_structure"


def test_the_bounds_of_the_collection_are_ignored():
    more = "<wfs:boundedBy><gml:Envelope><gml:lowerCorner>x</gml:lowerCorner></gml:Envelope>"
    assert read(collection(feature(), more=f"{more}</wfs:boundedBy>")).complete


# --- Completeness ---


@pytest.mark.parametrize(
    ("changes", "complete"),
    [
        ({}, True),
        ({"matched": "02"}, True),
        ({"matched": 3}, False),
        ({"matched": 10**25}, False),
        ({"matched": "unknown"}, False),
        ({"attributes": 'next="https://example.org/next"'}, False),
        ({"attributes": 'next=""'}, False),
        ({"attributes": 'previous="x" timeStamp="2026-12-24T00:00:00Z"'}, True),
        ({"more": "<wfs:truncatedResponse><any/></wfs:truncatedResponse>"}, False),
        ({"more": "<wfs:additionalObjects/>"}, False),
    ],
)
def test_completeness(changes, complete):
    outline = read(collection(feature(), feature("Muu oja"), **changes))
    assert outline.complete is complete
    assert nearest(outline, 659410, 6474100).state == ("NEAREST" if complete else "AT_MOST")


@pytest.mark.parametrize(
    "changes",
    [
        {"returned": 1},
        {"returned": 3, "matched": 3},
        {"matched": 1},
        {"matched": 0},
        {"returned": "unknown"},
        {"returned": ""},
        {"matched": ""},
        {"matched": "2.0"},
        {"matched": "-2"},
        {"matched": "UNKNOWN"},
        {"returned": "2 "},
        {"returned": "٢"},
    ],
)
def test_contradictory_counts_are_refused(changes):
    text = collection(feature(), feature("Muu oja"), **changes)
    assert reason(text) == "unexpected_structure"


@pytest.mark.parametrize("name", ["numberMatched", "numberReturned"])
def test_missing_counts_are_refused(name):
    assert reason(collection(feature()).replace(name, "other")) == "unexpected_structure"


def test_number_of_features():
    others = ["<wfs:member><etak:e_203_vooluveekogu_a/></wfs:member>"] * 1000
    assert read(collection(feature(), *others[:999])).complete
    assert reason(collection(feature(), *others)) == "unexpected_structure"


# --- Choosing the river ---


@pytest.mark.parametrize(
    "name",
    [
        "Emajõgi",
        "EMAJÕGI",
        "Emajo\u0303gi",
        "EMAJO\u0303GI",
        "Suur Emajõgi",
        " \n Suur\t\u00a0Emajõgi ",
        "Emajõgi (Tartu)",
        "Suur-Emajõgi",
        "Ema<!-- a comment -->jõgi",
        "Suurväike Emajõgi",
    ],
)
def test_names_that_are_selected(name):
    assert len(read(collection(feature(name))).polygons) == 1


@pytest.mark.parametrize(
    "name",
    [
        None,
        "",
        "  ",
        "Väike Emajõgi",
        "Väike-Emajõgi",
        "VÄIKE  EMAJÕGI",
        "Va\u0308ike\u00a0-\nEmajo\u0303gi",
        "VäikeEmajõgi",
        "Emajõe",
        "Emajogi",
        "Vana-Emajõgis",
        "Pärisemajõgi",
        "Muu oja",
    ],
)
def test_names_that_are_not_selected(name):
    assert reason(collection(feature(name))) == "river_not_found"
    assert len(read(collection(feature(name), feature())).polygons) == 1


@pytest.mark.parametrize("value", ["true", "1"])
def test_nil_means_no_value(value):
    def nil(tag, text):
        return text.replace(f"<etak:{tag}>", f'<etak:{tag} xsi:nil="{value}">')

    assert reason(collection(nil("nimetus", feature("")))) == "river_not_found"
    assert read(collection(feature(), nil("kkr_kood", feature(code="")))).complete


def test_an_empty_collection_has_no_river():
    assert reason(collection()) == "river_not_found"


@pytest.mark.parametrize(
    ("codes", "accepted"),
    [
        ([None, None], True),
        (["A1", None], True),
        (["", "  ", "A1"], True),
        (["A1", " A1\n"], True),
        (["A1", "A2"], False),
        (["A1", "a1"], False),
        ([None, "A1", "A1", "A2"], False),
    ],
)
def test_river_codes(codes, accepted):
    text = collection(*(feature(code=code) for code in codes), feature("Muu oja", code="B9"))
    if accepted:
        assert len(read(text).polygons) == len(codes)
    else:
        assert reason(text) == "river_code_conflict"


# --- Shape ---


def multi(inside, attributes=SRS):
    return f"<gml:MultiSurface {attributes}>{inside}</gml:MultiSurface>"


def pos(*positions):
    listed = "".join(f"<gml:pos>{position}</gml:pos>" for position in positions)
    return (
        f"<gml:Polygon {SRS}><gml:exterior><gml:LinearRing>{listed}</gml:LinearRing>"
        "</gml:exterior></gml:Polygon>"
    )


CORNERS = ["6474000 659000", "6474000 659400", "6474200 659400", "6474200 659000", "6474000 659000"]
PLAIN = polygon(attributes="")
ONE = f"<gml:surfaceMember>{PLAIN}</gml:surfaceMember>"


@pytest.mark.parametrize(
    ("shape", "count"),
    [
        (pos(*CORNERS), 1),
        (pos(*(f"\n{corner.replace(' ', '  ')}\t" for corner in CORNERS)), 1),
        (polygon(attributes='srsName="http://www.opengis.net/def/crs/EPSG/0/3301"'), 1),
        (polygon(attributes=f'{SRS} srsDimension="2" gml:id="a"'), 1),
        (multi(ONE), 1),
        (multi(ONE * 3), 3),
        (multi(f"<gml:surfaceMembers>{PLAIN * 2}</gml:surfaceMembers>"), 2),
        (multi(ONE + f"<gml:surfaceMembers>{polygon()}</gml:surfaceMembers>"), 2),
        (polygon(SQUARE.replace("659400", "659400.000").replace("6474200", "64742e2")), 1),
        (polygon(SQUARE.replace("6474200 659000", "<!-- x -->6474200 659000")), 1),
    ],
)
def test_accepted_shapes(shape, count):
    outline = read(collection(feature(shape=shape)))
    assert outline.polygons == read(collection(feature())).polygons * count


def test_positions_have_the_northing_first():
    outline = read(collection(feature()))
    assert nearest(outline, 659100, 6474210)[:2] == ("NEAREST", 10)
    assert nearest(outline, 659420, 6474100)[:2] == ("NEAREST", 20)


XLINK = 'xlink:href="#a"'
LINE = "<gml:LineString><gml:posList>1 2 3 4</gml:posList></gml:LineString>"
CURVED = f"<gml:Ring><gml:curveMember>{LINE}</gml:curveMember></gml:Ring>"
PATCH = f"<gml:PolygonPatch><gml:exterior>{ring()}</gml:exterior></gml:PolygonPatch>"


@pytest.mark.parametrize(
    "changes",
    [
        {"shape": f"<gml:Surface {SRS}><gml:patches>{PATCH}</gml:patches></gml:Surface>"},
        {"shape": f"<gml:MultiCurve {SRS}/>"},
        {"shape": f"<gml:Point {SRS}><gml:pos>6474000 659000</gml:pos></gml:Point>"},
        {
            "shape": multi(
                f"<gml:surfaceMember><gml:Surface>{PATCH}</gml:Surface></gml:surfaceMember>"
            )
        },
        {"shape": multi(f"<gml:surfaceMember>{multi(ONE)}</gml:surfaceMember>")},
        {"shape": multi("<gml:surfaceMember/>")},
        {"shape": polygon().replace(ring(), CURVED)},
        {"shape": polygon().replace(ring(), ring() * 2)},
        {"shape": polygon().replace("exterior", "outerBoundaryIs")},
        {"shape": polygon().replace("exterior", "interior")},
        {
            "shape": polygon().replace(
                "</gml:Polygon>", f"<gml:exterior>{ring()}</gml:exterior></gml:Polygon>"
            )
        },
        {"shape": polygon().replace("posList", "coordinates")},
        {"shape": polygon().replace("</gml:posList>", "</gml:posList><gml:pos>1 2</gml:pos>")},
        {"attributes": XLINK},
        {"shape": polygon(attributes=f"{SRS} {XLINK}")},
        {"more": f"<etak:link {XLINK}/>"},
        {"shape": multi(ONE + f"<gml:surfaceMember {XLINK}/>")},
    ],
)
def test_unsupported_shapes(changes):
    assert reason(collection(feature(**changes))) == "unsupported_geometry"


@pytest.mark.parametrize(
    "changes",
    [
        {"shape": ""},
        {"shape": polygon() * 2},
        {"more": f"<etak:second>{polygon()}</etak:second>"},
        {"more": f"<etak:point><gml:Point {SRS}><gml:pos>1 2</gml:pos></gml:Point></etak:point>"},
        {"shape": polygon().replace("gml:", "etak:")},
        {"shape": f"<etak:inner>{polygon()}</etak:inner>"},
        {"shape": f"stray text{polygon()}"},
        {"shape": polygon().replace("</gml:LinearRing>", "stray text</gml:LinearRing>")},
    ],
)
def test_other_properties_with_a_geometry(changes):
    assert reason(collection(feature(**changes))) == "unexpected_structure"


def test_bounds_and_times_of_a_feature_do_not_count_as_its_geometry():
    bounds = "<gml:boundedBy><gml:Envelope srsName='x'/></gml:boundedBy>"
    period = "<etak:valid><gml:TimeInstant/></etak:valid>"
    assert read(collection(feature(more=bounds + period))).complete


THREE = "6474000 659000 30 6474000 659400 30 6474200 659400 30 6474000 659000 30"


@pytest.mark.parametrize(
    "shape",
    [
        polygon(attributes=""),
        polygon(attributes='srsName="EPSG:3301"'),
        polygon(attributes='srsName="urn:ogc:def:crs:EPSG::4326"'),
        polygon(attributes='srsName=""'),
        polygon(attributes=f'{SRS} srsDimension="3"'),
        multi(ONE, attributes=""),
        multi(ONE.replace("<gml:Polygon ", '<gml:Polygon srsName="urn:ogc:def:crs:EPSG::4326" ')),
        polygon().replace("<gml:posList>", '<gml:posList srsDimension="3">'),
        polygon(" ".join(" ".join(corner.split()[::-1]) for corner in CORNERS)),  # swapped
        polygon("58.38 26.72 58.38 26.73 58.39 26.73 58.38 26.72"),
        polygon(THREE),
        polygon(f"{THREE} 6474000 659000 30"),
        pos(*(f"{corner} 30" for corner in CORNERS)),
        polygon(SQUARE.replace("659400", "810000.0000001")),
    ],
)
def test_wrong_coordinate_systems(shape):
    assert reason(collection(feature(shape=shape))) == "wrong_coordinate_system"


@pytest.mark.parametrize(
    "shape",
    [
        polygon(OPEN),
        polygon(""),
        pos(),
        multi(""),
        polygon(f"{SQUARE} 6474000"),
        pos(*CORNERS, "6474000"),
        pos(*CORNERS, ""),
        polygon(SQUARE.replace("659400", "659400,0")),
        polygon(SQUARE.replace("659400", "NaN")),
        polygon(SQUARE.replace("659400", "659400\u00a0")),
        polygon(SQUARE.replace("659400", "6594\uff10\uff10")),
        polygon(SQUARE.replace("659400", "659400." + "1" * 31)),
    ],
)
def test_invalid_geometry(shape):
    assert reason(collection(feature(shape=shape))) == "invalid_geometry"


def test_length_of_a_number():
    accepted = "659400." + "0" * 30
    assert read(collection(feature(shape=polygon(SQUARE.replace("659400", accepted))))).complete
    padded = accepted.rjust(40, "0")
    assert read(collection(feature(shape=polygon(SQUARE.replace("659400", padded))))).complete
    text = collection(feature(shape=polygon(SQUARE.replace("659400", "0" + padded))))
    assert reason(text) == "limit_reached"


@pytest.mark.parametrize("bad", [polygon(OPEN), polygon("1 2 3"), "<gml:Curve/>", polygon(FAR), ""])
def test_only_the_shape_of_the_river_is_checked(bad):
    good = feature()
    assert len(read(collection(good, feature("Muu oja", shape=bad))).polygons) == 1
    assert len(read(collection(feature("Väike Emajõgi", shape=bad), good)).polygons) == 1
    with pytest.raises(RiverError):
        read(collection(good, feature(shape=bad)))


def moved(north=0, east=0):
    return polygon(
        " ".join(
            f"{int(corner.split()[0]) + north} {int(corner.split()[1]) + east}"
            for corner in CORNERS
        )
    )


@pytest.mark.parametrize(
    ("north", "east", "touches"),
    [
        (0, 1440, True),  # west edge on the east side of the box
        (0, 1441, False),
        (0, -960, True),
        (0, -961, False),
        (1300, 0, True),
        (1301, 0, False),
        (-900, 0, True),
        (-901, 0, False),
    ],
)
def test_every_river_feature_must_touch_the_query_box(north, east, touches):
    text = collection(feature(), feature(shape=moved(north, east)))
    if touches:
        assert len(read(text).polygons) == 2
    else:
        assert reason(text) == "not_matching_query"


def test_one_far_polygon_is_allowed_if_the_feature_touches_the_box():
    parts = "".join(
        f"<gml:surfaceMember>{shape}</gml:surfaceMember>" for shape in (polygon(), polygon(FAR))
    )
    assert len(read(collection(feature(shape=multi(parts)))).polygons) == 2


# --- Manifest ---

DATA = collection(feature()).encode("utf-8")
ATTRIBUTION = (
    "Estonian Topographic Database (ETAK), Republic of Estonia Land and Spatial Development "
    "Board, extracted 24 December 2026"
)
QUERY = {
    "service": "WFS",
    "version": "2.0.0",
    "request": "GetFeature",
    "typenames": "etak:e_203_vooluveekogu_a",
    "bbox_northing_easting": [6473300, 658440, 6475300, 660440],
    "count": 1000,
}


def manifest(**changes):
    return {
        **{field: "invented for this test" for field in REQUIRED},
        "vertical_reference": {"not_applicable": "a flat map"},
        "data_kind": "official_extract",
        "crs": "EPSG:3301",
        "units": "m",
        "retrieved_at": "2026-12-24",
        "edition": "unknown",
        "licence_url": "https://geoportaal.maaruum.ee/opendata-licence",
        "attribution": ATTRIBUTION,
        "permissions": {"use_locally": True, "redistribute_source": False, "publish_derived": True},
        "query": QUERY,
        "file": "outline.xml",
        "bytes": len(DATA),
        "sha256": hashlib.sha256(DATA).hexdigest(),
        **changes,
    }


def write(folder, content, data=DATA):
    if data is not None:
        (folder / "outline.xml").write_bytes(data)
    text = content if isinstance(content, str | bytes) else json.dumps(content)
    path = folder / "manifest.json"
    path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
    return path


def load_reason(path):
    with pytest.raises(RiverError) as caught:
        load_outline(path)
    assert str(caught.value) == MESSAGES[caught.value.reason]
    return caught.value.reason


def test_ordinary_manifest(tmp_path):
    assert load_outline(write(tmp_path, manifest())) == read_outline(DATA)


def test_the_template_in_the_documents_is_accepted_once_it_is_filled_in(tmp_path):
    document = Path(__file__).parents[2] / "docs" / "data-sources.md"
    template = document.read_text(encoding="utf-8").split("```text\n")[-1].split("```")[0]
    with pytest.raises(ValueError):
        json.loads(template)
    filled = template.replace("<size in bytes>", str(len(DATA)))
    filled = filled.replace("<SHA-256>", hashlib.sha256(DATA).hexdigest())
    assert load_outline(write(tmp_path, filled)).complete


@pytest.mark.parametrize("key", sorted(manifest()))
def test_every_key_is_needed(tmp_path, key):
    content = manifest()
    del content[key]
    assert load_reason(write(tmp_path, content)) == "manifest_invalid"


@pytest.mark.parametrize("field", REQUIRED)
@pytest.mark.parametrize("value", ["", " \n", None, 5, True, [], {}, {"not_applicable": " "}])
def test_blank_or_wrong_fields(tmp_path, field, value):
    assert load_reason(write(tmp_path, manifest(**{field: value}))) == "manifest_invalid"


@pytest.mark.parametrize("field", REQUIRED)
def test_which_fields_may_not_apply(tmp_path, field):
    path = write(tmp_path, manifest(**{field: {"not_applicable": "a reason"}}))
    if field in MAY_NOT_APPLY and field not in ("retrieved_at", "licence_url"):
        assert load_outline(path).complete
    else:
        assert load_reason(path) == "manifest_invalid"


@pytest.mark.parametrize(
    "changes",
    [
        {"unknown": "x"},
        {"data_kind": "synthetic"},
        {"crs": "EPSG:4326"},
        {"crs": "epsg:3301"},
        {"units": "cm"},
        {"retrieved_at": "2026-12-25"},
        {"edition": "2026"},
        {"licence_url": "https://geoportaal.maaruum.ee/opendata-licence/"},
        {"attribution": ATTRIBUTION + "."},
        {"vertical_reference": {"not_applicable": "a reason", "more": "x"}},
        {
            "permissions": {
                "use_locally": False,
                "redistribute_source": True,
                "publish_derived": True,
            }
        },
        {"permissions": {"use_locally": 1, "redistribute_source": True, "publish_derived": True}},
        {
            "permissions": {
                "use_locally": True,
                "redistribute_source": "no",
                "publish_derived": True,
            }
        },
        {"permissions": {"use_locally": True, "redistribute_source": True}},
        {"permissions": {**manifest()["permissions"], "sell": True}},
        {"permissions": [True, True, True]},
        {"query": {**QUERY, "count": 1000.0}},
        {"query": {**QUERY, "count": 999}},
        {"query": {**QUERY, "count": True}},
        {"query": {**QUERY, "startIndex": 0}},
        {"query": {**QUERY, "bbox_northing_easting": [658440, 6473300, 660440, 6475300]}},
        {"query": {**QUERY, "bbox_northing_easting": [6473300.0, 658440, 6475300, 660440]}},
        {"query": {**QUERY, "version": "1.1.0"}},
        {"query": json.dumps(QUERY)},
        {"file": ""},
        {"file": " "},
        {"file": "."},
        {"file": ".."},
        {"file": "../outline.xml"},
        {"file": "folder" + chr(92) + "outline.xml"},
        {"file": "C:outline.xml"},
        {"file": "outline.xml\0"},
        {"file": "outline\n.xml"},
        {"file": "outline\x85.xml"},
        {"file": "\ud800"},
        {"file": ["outline.xml"]},
        {"bytes": 0},
        {"bytes": -1},
        {"bytes": True},
        {"bytes": float(len(DATA))},
        {"bytes": str(len(DATA))},
        {"bytes": 10_000_001},
        {"sha256": hashlib.sha256(DATA).hexdigest().upper()},
        {"sha256": hashlib.sha256(DATA).hexdigest()[:-1]},
        {"sha256": hashlib.sha256(DATA).hexdigest() + "\n"},
        {"sha256": None},
    ],
)
def test_manifest_values_that_are_not_accepted(tmp_path, changes):
    assert load_reason(write(tmp_path, manifest(**changes))) == "manifest_invalid"


def repeated(content, key):
    """The same content with one key written twice."""
    text = json.dumps(content)
    pair = f'"{key}": {json.dumps(content[key])}'
    assert pair in text
    return text.replace(pair, f"{pair}, {pair}", 1)


NESTED = manifest(query="QUERY", permissions="PERMISSIONS")


@pytest.mark.parametrize(
    "content",
    [
        "",
        "[]",
        "null",
        "{",
        json.dumps([manifest()]),
        json.dumps(manifest()) + "x",
        b"\xff" + json.dumps(manifest()).encode(),
        json.dumps(manifest()).encode("utf-16"),
        json.dumps(manifest()).ljust(100_001),
        "[" * 90_000,
        json.dumps(manifest()).replace(f'"bytes": {len(DATA)}', '"bytes": ' + "9" * 5000),
        repeated(manifest(), "crs"),
        json.dumps(NESTED).replace('"QUERY"', repeated(QUERY, "count")),
        json.dumps(NESTED).replace(
            '"PERMISSIONS"', repeated(manifest()["permissions"], "use_locally")
        ),
    ],
)
def test_manifest_text_that_is_not_accepted(tmp_path, content):
    assert load_reason(write(tmp_path, content)) == "manifest_invalid"


def test_largest_manifest(tmp_path):
    assert load_outline(write(tmp_path, json.dumps(manifest()).ljust(100_000))).complete


# --- Files ---


def test_missing_files(tmp_path):
    assert load_reason(tmp_path / "none.json") == "manifest_unreadable"
    assert load_reason(tmp_path) == "manifest_unreadable"
    assert load_reason(tmp_path / "a\0b") == "manifest_unreadable"
    assert load_reason(write(tmp_path, manifest(), data=None)) == "file_unreadable"
    (tmp_path / "outline.xml").mkdir()
    assert load_reason(tmp_path / "manifest.json") == "file_unreadable"


def test_the_file_is_beside_the_manifest(tmp_path, monkeypatch):
    path = write(tmp_path, manifest())
    monkeypatch.chdir(tmp_path.parent)
    assert load_outline(path).complete


@pytest.mark.parametrize(
    "data",
    [DATA + b" ", DATA[:-1], b"", DATA.replace(b"659400", b"659401", 1)],
    ids=["longer", "shorter", "empty", "one digit"],
)
def test_a_changed_file_is_refused(tmp_path, data):
    assert load_reason(write(tmp_path, manifest(), data=data)) == "file_changed"


def test_size_and_digest_are_both_compared(tmp_path):
    path = write(tmp_path, manifest(bytes=len(DATA) + 1))
    assert load_reason(path) == "file_changed"
    path = write(tmp_path, manifest(sha256="0" * 64))
    assert load_reason(path) == "file_changed"


def test_nothing_is_remembered_between_two_runs(tmp_path):
    path = write(tmp_path, manifest())
    assert load_outline(path).complete
    (tmp_path / "outline.xml").write_bytes(DATA.replace(b"659400", b"659401", 1))
    assert load_reason(path) == "file_changed"
    (tmp_path / "outline.xml").write_bytes(DATA)
    assert load_outline(path).complete


def test_largest_file(tmp_path):
    data = DATA.ljust(10_000_000)
    changes = {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    assert load_outline(write(tmp_path, manifest(**changes), data=data)).complete
    assert load_reason(write(tmp_path, manifest(**changes), data=data + b" ")) == "limit_reached"
