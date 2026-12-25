"""Which responses are accepted. Every response is invented; no real one has been seen."""

import pytest

from eestifloodrisk.gml import SourceError, read_page

SRS = "urn:ogc:def:crs:EPSG::3301"
OTHER_SRS = "http://www.opengis.net/def/crs/EPSG/0/3301"
XML = '<?xml version="1.0" encoding="UTF-8"?>'
SQUARE = "6500000 500000 6500000 500010 6500010 500010 6500010 500000 6500000 500000"
RING = f"<g:LinearRing><g:posList>{SQUARE}</g:posList></g:LinearRing>"
EXTERIOR = f"<g:exterior>{RING}</g:exterior>"
POLYGON = f'<g:Polygon srsName="{SRS}">{EXTERIOR}</g:Polygon>'
SHAPE = f"<t:shape>{POLYGON}</t:shape>"


def ring(positions):
    return f"<g:LinearRing><g:posList>{positions}</g:posList></g:LinearRing>"


def polygon(content, attributes=f'srsName="{SRS}"'):
    return f"<t:shape><g:Polygon {attributes}>{content}</g:Polygon></t:shape>"


def multi(content, attributes=f'srsName="{SRS}"'):
    return f"<t:shape><g:MultiSurface {attributes}>{content}</g:MultiSurface></t:shape>"


def member(content=SHAPE, name="t:zone"):
    return f'<w:member><{name} g:id="a.1">{content}</{name}></w:member>'


def document(content=None, *, root="w:FeatureCollection", counts=None, start=XML):
    content = member() if content is None else content
    counts = 'numberMatched="1" numberReturned="1"' if counts is None else counts
    return (
        f'{start}<{root} xmlns:w="http://www.opengis.net/wfs/2.0" '
        'xmlns:g="http://www.opengis.net/gml/3.2" xmlns:t="http://example.org/invented" '
        'xmlns:other="http://example.org/other" xmlns:old="http://www.opengis.net/gml" '
        'xmlns:xlink="http://www.w3.org/1999/xlink" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        f"{counts}>{content}</{root}>"
    )


def read(text, content_type="text/xml"):
    body = text if isinstance(text, bytes) else text.encode()
    return read_page(content_type, body, "zone")


def refused(text, content_type="text/xml"):
    with pytest.raises(SourceError) as caught:
        read(text, content_type)
    assert str(caught.value) == caught.value.reason
    return caught.value.reason


def accepted_rings(shape):
    (feature,) = read(document(member(shape))).features
    return [[len(ring) for ring in polygon] for polygon in feature.polygons]


# Document


@pytest.mark.parametrize(
    "content_type",
    [
        "text/xml",
        "TEXT/XML; charset=utf-8",
        'application/xml; charset="UTF-8"',
        "application/gml+xml; version=3.2",
    ],
)
def test_accepted_content_types(content_type):
    assert read(document(), content_type).returned == 1


@pytest.mark.parametrize(
    "content_type",
    ["", "text/html", "application/json", "text/xmlx", "text/plain", "text/xml; charset=latin-1"],
)
def test_other_content_types_are_refused(content_type):
    assert refused(document(), content_type) == "wrong_content_type"


def test_byte_order_mark_and_missing_declaration_are_accepted():
    assert read(b"\xef\xbb\xbf" + document().encode()).returned == 1
    assert read(document(start="")).returned == 1


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"not xml",
        document().encode()[:-1],
        document().encode() + b"<more/>",
        document().encode("utf-16"),
        document(start="").encode("utf-16-le"),
        document(start="").encode("utf-16-be"),
        document(start="<!DOCTYPE x>").encode("utf-16-le"),
        document(member("<t:alus>\u00f5</t:alus>" + SHAPE)).encode("latin-1"),
        document(start='<?xml version="1.0" encoding="ISO-8859-1"?>'),
        document(start="<?xml version='1.0' encoding = 'UTF-16'?>"),
        document(start=XML + "<!DOCTYPE x>"),
        document(start=XML + '<!DOCTYPE x [<!ENTITY e "x">]>'),
        document(start=XML + "<!doctype x>"),
        document(member("<!-- <!ENTITY -->" + SHAPE)),
        document(member("<t:alus>&unknown;</t:alus>" + SHAPE)),
    ],
)
def test_unacceptable_xml_is_refused(body):
    assert refused(body) == "not_valid_xml"


@pytest.mark.parametrize(
    "text",
    [
        '<o:ExceptionReport xmlns:o="http://www.opengis.net/ows/1.1"/>',
        '<ServiceExceptionReport xmlns="http://www.opengis.net/ogc"/>',
    ],
)
def test_error_report_of_the_service(text):
    assert refused(text) == "service_exception"


@pytest.mark.parametrize(
    "text",
    [
        document(root="w:Other"),
        document(root="g:FeatureCollection"),
        document(member() + "<w:truncatedResponse/>"),
        document(member() + "<w:additionalObjects/>"),
        document(member() + "<g:member/>"),
        document(member() + "text"),
        document("<w:member/>"),
        document(f"<w:member>text{member()[10:]}"),
        document(member().replace("</w:member>", "<t:zone/></w:member>")),
        document(member(name="t:other")),
        document(member(name="t:Zone")),
        document(member(name="g:zone")),
        document(member(name="old:zone")),
        document(member(name="w:zone")),
        document(counts=""),
        document(counts='numberMatched="1"'),
        document(counts='numberMatched="-1" numberReturned="1"'),
        document(counts='numberMatched="1" numberReturned="unknown"'),
        document(counts='numberMatched="1.0" numberReturned="1"'),
        document(counts='numberMatched="\u0661" numberReturned="1"'),
        document(counts=f'numberMatched="{"9" * 5000}" numberReturned="1"'),
    ],
)
def test_other_structure_is_refused(text):
    assert refused(text) == "unexpected_structure"


def test_bounds_and_unused_fields_are_ignored():
    bounds = '<g:Envelope srsName="urn:other"><g:lowerCorner>1 2</g:lowerCorner></g:Envelope>'
    extra = (
        f"<g:boundedBy>{bounds}</g:boundedBy><g:name>x</g:name><t:owner>private</t:owner>"
        "<other:thing><deep>text</deep></other:thing>"
    )
    page = read(document(f"<w:boundedBy>{bounds}</w:boundedBy>" + member(extra + SHAPE)))
    assert "private" not in repr(page)
    assert set(page.features[0].fields) == {"aasta", "aruanne", "alus", "toenaosus"}


def test_features_may_have_another_namespace():
    text = document(member(SHAPE.replace("t:", "other:"), name="other:zone"))
    assert len(read(text).features) == 1


# Fields


@pytest.mark.parametrize("name", ["aasta", "aruanne", "alus", "toenaosus"])
@pytest.mark.parametrize(
    "written",
    [
        "",
        "<t:{0}/>",
        "<t:{0}></t:{0}>",
        "<t:{0}> \n\t</t:{0}>",
        "<t:{0}>&#160;</t:{0}>",
        '<t:{0} xsi:nil="true"/>',
        '<t:{0} xsi:nil="1">2019</t:{0}>',
    ],
)
def test_missing_field_values(name, written):
    page = read(document(member(written.format(name) + SHAPE)))
    assert page.features[0].fields[name] is None


@pytest.mark.parametrize(
    ("written", "kept"),
    [
        (" 2019 ", " 2019 "),
        ("0", "0"),
        ("unknown", "unknown"),
        ("20<!-- x -->19", "2019"),
        ("&lt;b&gt;", "<b>"),
        ("x" * 500, "x" * 500),
    ],
)
def test_field_text_is_kept_exactly(written, kept):
    page = read(document(member(f"<t:aasta>{written}</t:aasta>{SHAPE}")))
    assert page.features[0].fields["aasta"] == kept


@pytest.mark.parametrize("name", ["aasta", "aruanne", "alus", "toenaosus"])
@pytest.mark.parametrize(
    ("written", "reason"),
    [
        ("<t:{0}>1</t:{0}><t:{0}>1</t:{0}>", "unexpected_structure"),
        ("<t:{0}/><t:{0}>1</t:{0}>", "unexpected_structure"),
        ("<other:{0}>1</other:{0}>", "unexpected_structure"),
        ("<t:{0}><t:x>1</t:x></t:{0}>", "unexpected_structure"),
        ("<t:{0}>" + "x" * 501 + "</t:{0}>", "limit_reached"),
    ],
)
def test_malformed_fields_are_refused(name, written, reason):
    assert refused(document(member(written.format(name) + SHAPE))) == reason


# Shapes


def test_accepted_shapes():
    hole = f"<g:interior>{RING}</g:interior>"
    pairs = SQUARE.split()
    separate = "".join(
        f"<g:pos>{north} {east}</g:pos>"
        for north, east in zip(pairs[::2], pairs[1::2], strict=True)
    )
    assert accepted_rings(SHAPE) == [[5]]
    assert accepted_rings(polygon(EXTERIOR, f'srsName="{OTHER_SRS}" srsDimension="2"')) == [[5]]
    assert accepted_rings(polygon(hole + EXTERIOR + hole)) == [[5, 5, 5]]
    assert accepted_rings(
        polygon(f"<g:exterior><g:LinearRing>{separate}</g:LinearRing></g:exterior>")
    ) == [[5]]
    one = f"<g:surfaceMember>{POLYGON}</g:surfaceMember>"
    assert accepted_rings(multi(one + one)) == [[5], [5]]
    several = f"<g:surfaceMembers>{POLYGON}{POLYGON}</g:surfaceMembers>"
    assert accepted_rings(multi(several)) == [[5], [5]]


def test_positions_are_northing_then_easting_and_exact():
    text = SQUARE.replace("6500000 500000", "6500000.000000000000000000000000000001 5.0E+5")
    (feature,) = read(document(member(polygon(f"<g:exterior>{ring(text)}</g:exterior>")))).features
    north, east = feature.polygons[0][0][0]
    assert north == 6_500_000 * 10**30 + 1
    assert east == 500_000 * 10**30


CURVE = (
    "<g:Ring><g:curveMember><g:LineString><g:posList>1 2</g:posList></g:LineString>"
    "</g:curveMember></g:Ring>"
)
LINK = 'xlink:href="#a"'


@pytest.mark.parametrize(
    ("shape", "reason"),
    [
        # exactly one geometry
        ("", "unexpected_structure"),
        ("<t:shape/>", "unexpected_structure"),
        (f"<t:shape {LINK}/>", "unexpected_structure"),
        (SHAPE + SHAPE.replace("shape", "second"), "unexpected_structure"),
        (f"<t:shape>{POLYGON}{POLYGON}</t:shape>", "unexpected_structure"),
        (f"<t:shape>text{POLYGON}</t:shape>", "unexpected_structure"),
        # kinds
        (f"<t:shape><t:wrap>{POLYGON}</t:wrap></t:shape>", "unsupported_geometry"),
        (SHAPE.replace("g:", "old:"), "unsupported_geometry"),
        (SHAPE.replace("g:Polygon", "g:Surface"), "unsupported_geometry"),
        (SHAPE.replace("g:Polygon", "g:Point"), "unsupported_geometry"),
        (polygon(f"<g:exterior>{CURVE}</g:exterior>"), "unsupported_geometry"),
        (polygon(f"<g:patches>{EXTERIOR}</g:patches>"), "unsupported_geometry"),
        (polygon(f"<g:outerBoundaryIs>{RING}</g:outerBoundaryIs>"), "unsupported_geometry"),
        (SHAPE.replace("posList", "coordinates"), "unsupported_geometry"),
        (multi(EXTERIOR), "unsupported_geometry"),
        (
            multi(f"<g:surfaceMember>{multi('')[9:-10]}</g:surfaceMember>"),
            "unsupported_geometry",
        ),
        (
            polygon(EXTERIOR.replace("LinearRing>", f"LinearRing {LINK}>", 1)),
            "unsupported_geometry",
        ),
        (multi(f"<g:surfaceMember {LINK}/>"), "unsupported_geometry"),
        (SHAPE.replace("<t:shape>", f"<t:shape {LINK}>"), "unsupported_geometry"),
        (
            polygon(EXTERIOR.replace("</g:posList>", "</g:posList><g:pos>1 2</g:pos>")),
            "unsupported_geometry",
        ),
        # coordinate system
        (polygon(EXTERIOR, ""), "wrong_coordinate_system"),
        (polygon(EXTERIOR, 'srsName="EPSG:3301"'), "wrong_coordinate_system"),
        (polygon(EXTERIOR, 'srsName="urn:ogc:def:crs:EPSG::4326"'), "wrong_coordinate_system"),
        (polygon(EXTERIOR, f'srsName="{SRS}" srsDimension="3"'), "wrong_coordinate_system"),
        (SHAPE.replace("posList>", 'posList srsName="EPSG:3301">', 1), "wrong_coordinate_system"),
        (SHAPE.replace("posList>", 'posList srsDimension="3">', 1), "wrong_coordinate_system"),
        (multi(f"<g:surfaceMember>{POLYGON}</g:surfaceMember>", ""), "wrong_coordinate_system"),
        # rings
        (polygon(""), "invalid_geometry"),
        (polygon("<g:exterior/>"), "invalid_geometry"),
        (polygon(f"<g:exterior>{RING}{RING}</g:exterior>"), "invalid_geometry"),
        (polygon("<g:exterior><g:LinearRing/></g:exterior>"), "invalid_geometry"),
        (polygon(EXTERIOR + EXTERIOR), "invalid_geometry"),
        (polygon(f"<g:interior>{RING}</g:interior>"), "invalid_geometry"),
        (multi(""), "invalid_geometry"),
        (multi("<g:surfaceMember/>"), "invalid_geometry"),
        (multi("<g:surfaceMembers/>"), "invalid_geometry"),
        (multi(f"<g:surfaceMember>{POLYGON}{POLYGON}</g:surfaceMember>"), "invalid_geometry"),
        (SHAPE.replace("posList>", "pos>"), "invalid_geometry"),
    ],
)
def test_other_shapes_are_refused(shape, reason):
    assert refused(document(member(shape))) == reason


@pytest.mark.parametrize(
    ("positions", "reason"),
    [
        ("", "invalid_geometry"),
        (SQUARE.rsplit(maxsplit=2)[0], "invalid_geometry"),  # open
        (SQUARE[:-1] + "1", "invalid_geometry"),  # open by a metre
        (SQUARE + ".000000000000000000000000000001", "invalid_geometry"),  # open by 1e-30 m
        (SQUARE.rsplit(maxsplit=1)[0], "invalid_geometry"),  # odd count
        ("6500000 500000 6500000 500010 6500000 500000", "invalid_geometry"),  # three positions
        ("6500000 500000 " * 4, "invalid_geometry"),  # one place
        ("6500000 500000 6500001 500001 6500002 500002 6500000 500000", "invalid_geometry"),  # line
        (SQUARE.replace("6500010", "north"), "invalid_geometry"),
        (SQUARE.replace("6500010", "nan"), "invalid_geometry"),
        (SQUARE.replace("6500010", "6500010,5"), "invalid_geometry"),
        (SQUARE.replace("6500010", "0x633E2A"), "invalid_geometry"),
        (SQUARE.replace("6500010", "6500010." + "1" * 33), "limit_reached"),  # 41 characters
        (" ".join(reversed(SQUARE.split())), "wrong_coordinate_system"),
        (SQUARE.replace("6500010", "6670000.1"), "wrong_coordinate_system"),
        (SQUARE.replace("6500010", "6299999.9"), "wrong_coordinate_system"),
        (SQUARE.replace("500010", "810000.1"), "wrong_coordinate_system"),
        (SQUARE.replace("500010", "-500010"), "wrong_coordinate_system"),
        (SQUARE.replace("6500000 500000", "58.6 24.0"), "wrong_coordinate_system"),
    ],
)
def test_unusable_positions_are_refused(positions, reason):
    shape = polygon(f"<g:exterior>{ring(positions)}</g:exterior>")
    assert refused(document(member(shape))) == reason
    # A hole follows the same rules.
    shape = polygon(EXTERIOR + f"<g:interior>{ring(positions)}</g:interior>")
    assert refused(document(member(shape))) == reason


def test_one_bad_feature_refuses_the_whole_page():
    bad = member(polygon(f"<g:exterior>{ring(SQUARE[:-1] + '1')}</g:exterior>"))
    for content in (member() + bad, bad + member()):
        assert refused(document(content)) == "invalid_geometry"


# Limits


@pytest.mark.parametrize(("levels", "ok"), [(29, True), (30, False)])
def test_depth_limit(levels, ok):
    # The field itself is at depth 4 and holds `levels - 1` nested elements.
    nested = "<t:x>" * levels + "</t:x>" * levels
    text = document(member(nested + SHAPE))
    if ok:
        assert read(text).returned == 1
    else:
        assert refused(text) == "limit_reached"


def test_position_limit_covers_the_whole_response(monkeypatch):
    monkeypatch.setattr("eestifloodrisk.gml.MAX_POSITIONS", 10)
    twice = member() + member()
    assert len(read(document(twice)).features) == 2
    assert refused(document(twice + member())) == "limit_reached"
    hole = f"<g:interior>{RING}</g:interior>"
    assert refused(document(member(polygon(EXTERIOR + hole + hole)))) == "limit_reached"


def test_longest_accepted_number():
    text = SQUARE.replace("6500010", "6500010." + "0" * 30)  # 38 characters
    padded = SQUARE.replace("6500010", "00" + "6500010." + "0" * 30)  # 40
    for positions in (text, padded):
        assert accepted_rings(polygon(f"<g:exterior>{ring(positions)}</g:exterior>")) == [[5]]
