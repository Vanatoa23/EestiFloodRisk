"""Requests, paging, states and report of the hazard lookup. Every answer here is invented."""

import json
import socket
from datetime import UTC, datetime
from decimal import Decimal
from urllib.parse import parse_qsl, urlsplit

import pytest

from eestifloodrisk import hazard
from eestifloodrisk.errors import InputError
from eestifloodrisk.gml import REASONS
from eestifloodrisk.hazard import Reply, SourceError, look_up, render_hazard
from eestifloodrisk.report import to_json

EAST, NORTH = 500_050, 6_500_050  # an invented round position
POINT = Decimal(EAST), Decimal(NORTH)
YEARS = (10, 50, 100, 1000)
LAYERS = [f"ms:yua_{f}_toenaosus_1_{y}_aasta_jooksul" for f in ("nodir", "dir") for y in YEARS]
FIRST = LAYERS[0]
SRS = "urn:ogc:def:crs:EPSG::3301"
AROUND = (-10, -10, 10, 10)
BESIDE = (20, 20, 40, 40)
EDITION = {"aasta": "2019", "aruanne": "Invented report", "alus": "Invented basis"}


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*_, **__):
        raise AssertionError("a test tried to use the network")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


def feature(layer=FIRST, box=AROUND, identifier="a.1", fields=EDITION):
    """A rectangle given as south, west, north, east in metres from the point."""
    south, west, north, east = box
    corners = [(south, west), (south, east), (north, east), (north, west), (south, west)]
    positions = " ".join(f"{NORTH + n} {EAST + e}" for n, e in corners)
    name = layer.removeprefix("ms:")
    texts = "".join(f"<t:{key}>{value}</t:{key}>" for key, value in fields.items())
    named = f' gml:id="{identifier}"' if identifier else ""
    return (
        f"<wfs:member><t:{name}{named}>{texts}<t:shape>"
        f'<gml:Polygon srsName="{SRS}"><gml:exterior><gml:LinearRing>'
        f"<gml:posList>{positions}</gml:posList>"
        f"</gml:LinearRing></gml:exterior></gml:Polygon></t:shape></t:{name}></wfs:member>"
    )


def page(*members, matched=None, returned=None, extra=""):
    matched = len(members) if matched is None else matched
    returned = len(members) if returned is None else returned
    return Reply(
        200,
        "text/xml; charset=UTF-8",
        (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs/2.0" '
            'xmlns:gml="http://www.opengis.net/gml/3.2" xmlns:t="http://example.org/invented" '
            f'numberMatched="{matched}" numberReturned="{returned}" {extra}>'
            f"{''.join(members)}</wfs:FeatureCollection>"
        ).encode(),
    )


class Source:
    """Plays the service. `pages` maps a layer to its answers; other layers are empty."""

    def __init__(self, pages=None, control=None, default=None):
        self.pages = {layer: list(answers) for layer, answers in (pages or {}).items()}
        self.control = control
        self.default = default
        self.urls, self.queries, self.limits = [], [], []

    def __call__(self, url, *, max_bytes, timeout):
        query = dict(parse_qsl(urlsplit(url).query, strict_parsing=True))
        self.urls.append(url)
        self.queries.append(query)
        self.limits.append((max_bytes, timeout))
        layer = query["TYPENAMES"]
        if query["COUNT"] == "1":
            answer = self.control or page(feature(layer), matched="unknown")
        elif self.pages.get(layer):
            answer = self.pages[layer].pop(0)
        else:
            answer = self.default or page()
        if isinstance(answer, Exception):
            raise answer
        return answer

    def sent(self, layer, count="100"):
        return [q for q in self.queries if (q["TYPENAMES"], q["COUNT"]) == (layer, count)]


def first(source, **options):
    """The answer for the first layer."""
    return look_up(*POINT, fetch=source, **options)["layers"][0]


def outcome(layer):
    return layer["state"], layer["reason"]


# Input


@pytest.mark.parametrize(
    ("easting", "northing"),
    [
        (POINT[1], POINT[0]),
        (Decimal(100), POINT[1]),
        (POINT[0], Decimal("6670000.000000000000000000000000000001")),
        (Decimal("NaN"), POINT[1]),
        (Decimal("sNaN"), POINT[1]),
        (Decimal("Infinity"), POINT[1]),
        (Decimal("1E+999999"), POINT[1]),
        (Decimal("500050." + "0" * 31), POINT[1]),
        (float(EAST), POINT[1]),
        (EAST, POINT[1]),
        (True, POINT[1]),
        (str(EAST), POINT[1]),
        (POINT[0], None),
    ],
)
def test_unusable_positions_are_refused_before_any_request(easting, northing):
    source = Source()
    with pytest.raises(InputError):
        look_up(easting, northing, fetch=source)
    assert source.urls == []


def test_failed_position_check_is_an_input_error(monkeypatch):
    def fail(*_):
        raise ArithmeticError("internal detail")

    monkeypatch.setattr(hazard, "to_geographic", fail)
    source = Source()
    with pytest.raises(InputError, match="could not convert"):
        look_up(*POINT, fetch=source)
    assert source.urls == []


def test_thirty_decimals_are_accepted():
    easting = Decimal("500050." + "0" * 29 + "1")
    result = look_up(easting, POINT[1], fetch=Source())
    assert result["location"]["easting"] == str(easting)


# Requests


def test_exact_address_of_the_first_request():
    source = Source()
    look_up(Decimal("659442.75"), Decimal("6474301.30"), fetch=source)
    assert source.urls[0] == (
        "https://teenus.maaamet.ee/ows/yleujutusalad?SERVICE=WFS&VERSION=2.0.0"
        "&REQUEST=GetFeature&TYPENAMES=ms%3Ayua_nodir_toenaosus_1_10_aasta_jooksul"
        "&SRSNAME=urn%3Aogc%3Adef%3Acrs%3AEPSG%3A%3A3301"
        "&OUTPUTFORMAT=application%2Fgml%2Bxml%3B+version%3D3.2"
        "&BBOX=6474200%2C659300%2C6474500%2C659600%2Curn%3Aogc%3Adef%3Acrs%3AEPSG%3A%3A3301"
        "&COUNT=100&STARTINDEX=0"
    )


def test_layers_are_asked_in_the_fixed_order():
    source = Source(default=page(matched="unknown"))
    look_up(*POINT, fetch=source)
    assert [query["TYPENAMES"] for query in source.queries] == LAYERS


@pytest.mark.parametrize(
    ("easting", "low", "high"),
    [
        ("500000", 499900, 500200),
        ("499999.999999999999999999999999999999", 499800, 500100),
        ("500000.000000000000000000000000000001", 499900, 500200),
        ("500099.99", 499900, 500200),
        ("500100", 500000, 500300),
        ("5E+5", 499900, 500200),
    ],
)
def test_box_shows_only_the_hundred_metre_cell(easting, low, high):
    source = Source()
    look_up(Decimal(easting), POINT[1], fetch=source)
    assert source.queries[0]["BBOX"] == f"6499900,{low},6500200,{high},{SRS}"
    # Northing follows the same rule. A sum of Decimals would be rounded, so extend the text.
    source = Source()
    look_up(POINT[0], Decimal(f"6{easting}"), fetch=source)
    assert source.queries[0]["BBOX"] == f"{low + 6_000_000},499900,{high + 6_000_000},500200,{SRS}"


def test_no_request_holds_the_exact_position():
    source = Source()
    look_up(Decimal("500051.37"), Decimal("6500052.41"), fetch=source)
    for url in source.urls:
        assert not any(digits in url for digits in ("500051", "6500052", "51.37", "52.41"))


# States


def test_states_follow_the_polygons_and_the_edition():
    source = Source(
        {
            LAYERS[0]: [page(feature(LAYERS[0]))],
            LAYERS[1]: [page(feature(LAYERS[1], fields={"aasta": "2019"}))],
            LAYERS[2]: [page(feature(LAYERS[2], BESIDE))],
            LAYERS[3]: [SourceError("timeout")],
        }
    )
    result = look_up(*POINT, fetch=source)
    assert [outcome(layer) for layer in result["layers"]] == [
        ("IN_PUBLISHED_AREA", None),
        ("EDITION_UNKNOWN", None),
        ("NO_DETERMINATION", None),
        ("SOURCE_UNAVAILABLE", "timeout"),
        *[("NO_DETERMINATION", None)] * 4,
    ]
    assert result["complete"] is False
    assert result["layers"][0]["features"] == [{**EDITION, "toenaosus": None, "on_edge": False}]
    assert result["layers"][2]["features"] == []


def test_complete_only_when_every_layer_answered():
    assert look_up(*POINT, fetch=Source())["complete"] is True


@pytest.mark.parametrize("missing", ["aasta", "aruanne", "alus"])
def test_one_missing_edition_field_is_enough(missing):
    fields = {key: value for key, value in EDITION.items() if key != missing}
    layer = first(Source({FIRST: [page(feature(fields=fields))]}))
    assert outcome(layer) == ("EDITION_UNKNOWN", None)
    assert layer["features"][0][missing] is None


def test_one_of_two_matches_without_edition_decides():
    members = feature(identifier="a.1"), feature(identifier="a.2", fields={})
    for order in (members, members[::-1]):
        layer = first(Source({FIRST: [page(*order)]}))
        assert outcome(layer) == ("EDITION_UNKNOWN", None)
        assert len(layer["features"]) == 2


def test_missing_edition_beside_the_point_does_not_matter():
    members = feature(identifier="a.1"), feature(box=BESIDE, identifier="a.2", fields={})
    assert outcome(first(Source({FIRST: [page(*members)]}))) == ("IN_PUBLISHED_AREA", None)


def test_probability_text_is_shown_but_not_required():
    fields = {**EDITION, "toenaosus": " 10 % "}
    layer = first(Source({FIRST: [page(feature(fields=fields))]}))
    assert layer["features"][0]["toenaosus"] == " 10 % "


# Paging


def many(start, count, box=BESIDE):
    return [feature(box=box, identifier=f"a.{start + i}") for i in range(count)]


def test_second_page_continues_where_the_first_ended():
    pages = [
        page(*many(0, 3), matched=4, extra='next="https://example.org/elsewhere"'),
        page(feature(identifier="a.9"), matched=4),
    ]
    source = Source({FIRST: pages})
    assert outcome(first(source)) == ("IN_PUBLISHED_AREA", None)
    assert [query["STARTINDEX"] for query in source.sent(FIRST)] == ["0", "3"]
    assert all(url.startswith(hazard.ENDPOINT + "?") for url in source.urls)


def test_unknown_total_is_never_complete():
    pages = [page(*many(0, 2), matched="unknown"), page(matched=2)]
    source = Source({FIRST: pages})
    assert outcome(first(source)) == ("NO_DETERMINATION", None)
    assert len(source.sent(FIRST)) == 2
    assert source.sent(FIRST, "1") == []  # something was found, so no axis control


def test_exactly_one_hundred_features_need_one_page():
    source = Source({FIRST: [page(*many(0, 100))]})
    assert outcome(first(source)) == ("NO_DETERMINATION", None)
    assert len(source.sent(FIRST)) == 1


@pytest.mark.parametrize(
    "pages",
    [
        [page(feature(), matched="unknown"), page(matched="unknown")],
        [page(feature(), matched=2), page(matched=2)],
        [page(matched=3)],
        [page(feature(), returned=2)],
        [page(feature(), returned=0, matched=0)],
        [page(feature(), matched=3), page(feature(identifier="a.2"), matched=2)],
        [page(feature(), matched=0)],
        [page(feature(), matched=2), page(*many(5, 2), matched="unknown")],
        [page(feature(), extra='next="https://example.org/"')],
        [page(feature(), extra='next=""')],
        [page(feature(), matched=2), page(feature(), matched=2)],
        [page(feature(), feature())],
        [page(feature(identifier=None), matched=2), page(feature(), matched=2)],
        [page(feature(), matched=2), page(feature(identifier=None), matched=2)],
        [page(feature(identifier=None), matched="unknown"), page(matched=1)],
    ],
)
def test_contradicting_pages_make_the_layer_unavailable(pages):
    assert outcome(first(Source({FIRST: pages}))) == ("SOURCE_UNAVAILABLE", "incomplete_pages")


def test_one_page_does_not_need_names():
    layer = first(Source({FIRST: [page(feature(identifier=None))]}))
    assert outcome(layer) == ("IN_PUBLISHED_AREA", None)


def test_failure_on_a_later_page_discards_the_match():
    pages = [page(feature(), matched=2), SourceError("connection_failed")]
    layer = first(Source({FIRST: pages}))
    assert outcome(layer) == ("SOURCE_UNAVAILABLE", "connection_failed")
    assert layer["features"] == []
    assert (layer["edge_within_100_m"], layer["edge_distance_m"]) == (None, None)


def test_a_feature_outside_the_requested_box_is_refused():
    far = 151  # the box ends 150 m from this point
    layer = first(Source({FIRST: [page(feature(), feature(box=(0, far, 9, far + 9)))]}))
    assert outcome(layer) == ("SOURCE_UNAVAILABLE", "unexpected_structure")
    layer = first(Source({FIRST: [page(feature(box=(0, far - 1, 9, far + 9)))]}))
    assert outcome(layer) == ("NO_DETERMINATION", None)


# Axis control


def test_empty_answer_is_confirmed_without_the_location():
    source = Source()
    assert outcome(first(source)) == ("NO_DETERMINATION", None)
    (control,) = source.sent(FIRST, "1")
    assert control["BBOX"] == f"6300000,250000,6670000,810000,{SRS}"
    assert control["STARTINDEX"] == "0"


@pytest.mark.parametrize("matched", ["unknown", 1, 57])
def test_control_accepts_any_positive_total(matched):
    control = page(feature(), matched=matched, extra='next="https://example.org/"')
    assert outcome(first(Source(control=control))) == ("NO_DETERMINATION", None)


@pytest.mark.parametrize(
    ("control", "reason"),
    [
        (page(), "axis_control_failed"),
        (page(matched="unknown"), "axis_control_failed"),
        (page(feature(), feature(identifier="a.2")), "axis_control_failed"),
        (page(feature(), matched=0), "axis_control_failed"),
        (page(feature(), returned=0), "axis_control_failed"),
        (SourceError("timeout"), "timeout"),
        (Reply(500, "", b""), "http_status"),
        (Reply(200, "text/xml", b"<broken"), "not_valid_xml"),
        (
            page(feature(box=(EAST - NORTH, NORTH - EAST, EAST - NORTH + 9, NORTH - EAST + 9))),
            "wrong_coordinate_system",
        ),
    ],
)
def test_unconfirmed_empty_answer_is_never_no_determination(control, reason):
    assert outcome(first(Source(control=control))) == ("SOURCE_UNAVAILABLE", reason)


def test_control_is_not_sent_when_something_was_found():
    source = Source({FIRST: [page(feature(box=BESIDE))]})
    first(source)
    assert source.sent(FIRST, "1") == []


# Failures and limits


@pytest.mark.parametrize("reason", REASONS)
def test_every_failure_of_a_request_is_reported_as_unavailable(reason):
    layer = first(Source({FIRST: [SourceError(reason)]}))
    assert outcome(layer) == ("SOURCE_UNAVAILABLE", reason)


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        *((status, "refused_by_source") for status in (401, 403, 429, 503)),
        *((status, "redirect") for status in (301, 302, 303, 307, 308)),
        *((status, "http_status") for status in (201, 204, 400, 404, 500, 502)),
    ],
)
def test_status_other_than_200_is_unavailable(status, reason):
    answer = page(feature())._replace(status=status)
    assert outcome(first(Source({FIRST: [answer]}))) == ("SOURCE_UNAVAILABLE", reason)


@pytest.mark.parametrize("answer", [Reply(429, "", b""), SourceError("refused_by_source")])
def test_nothing_is_sent_after_a_refusal(answer):
    source = Source({LAYERS[1]: [answer]})
    result = look_up(*POINT, fetch=source)
    assert [outcome(layer) for layer in result["layers"]] == [
        ("NO_DETERMINATION", None),
        ("SOURCE_UNAVAILABLE", "refused_by_source"),
        *[("SOURCE_UNAVAILABLE", "not_requested")] * 6,
    ]
    assert len(source.urls) == 3  # the first layer, its control and the refused request


def test_other_failures_do_not_stop_the_run():
    source = Source({FIRST: [Reply(500, "", b"")]})
    states = [layer["state"] for layer in look_up(*POINT, fetch=source)["layers"]]
    assert states == ["SOURCE_UNAVAILABLE", *["NO_DETERMINATION"] * 7]


def test_at_most_ten_pages_per_layer():
    def pages(number):
        return [page(feature(identifier=f"a.{i}"), matched=number) for i in range(number)]

    source = Source({FIRST: pages(11)})
    assert outcome(first(source)) == ("SOURCE_UNAVAILABLE", "limit_reached")
    assert len(source.sent(FIRST)) == 10
    assert outcome(first(Source({FIRST: pages(10)}))) == ("IN_PUBLISHED_AREA", None)


def test_at_most_forty_requests_per_run():
    source = Source(
        {
            layer: [page(feature(layer, identifier=f"a.{i}"), matched=9) for i in range(9)]
            for layer in LAYERS
        }
    )
    result = look_up(*POINT, fetch=source)
    assert len(source.urls) == 40
    assert [outcome(layer) for layer in result["layers"]] == [
        *[("IN_PUBLISHED_AREA", None)] * 4,
        ("SOURCE_UNAVAILABLE", "limit_reached"),
        *[("SOURCE_UNAVAILABLE", "not_requested")] * 3,
    ]


def test_bytes_are_limited_per_response_and_per_run():
    empty = page()
    control = page(feature(), matched="unknown")
    size = len(empty.body) + len(control.body)
    source = Source(default=empty, control=control)
    result = look_up(*POINT, fetch=source, max_total_bytes=size + len(empty.body))
    assert [outcome(layer) for layer in result["layers"][:3]] == [
        ("NO_DETERMINATION", None),
        ("SOURCE_UNAVAILABLE", "limit_reached"),  # its control could not be sent
        ("SOURCE_UNAVAILABLE", "not_requested"),
    ]
    assert [limit for limit, _ in source.limits] == [
        size + len(empty.body),
        len(control.body) + len(empty.body),
        len(empty.body),
    ]


def test_an_answer_over_the_response_limit_is_too_large():
    source = Source({FIRST: [Reply(200, "text/xml", b" " * 10_000_001)]})
    result = look_up(*POINT, fetch=source)
    assert outcome(result["layers"][0]) == ("SOURCE_UNAVAILABLE", "response_too_large")
    assert source.limits[0][0] == 10_000_000
    assert source.limits[1][0] == 9_999_999  # what is left of 20 MB


@pytest.mark.parametrize(
    "answer", [Reply(200, "text/xml", b" " * 1001), SourceError("response_too_large", 1001)]
)
def test_an_answer_cut_off_by_the_run_limit_ends_the_run(answer):
    source = Source({FIRST: [answer]})
    result = look_up(*POINT, fetch=source, max_total_bytes=1000)
    assert [layer["reason"] for layer in result["layers"]] == [
        "limit_reached",
        *["not_requested"] * 7,
    ]
    assert len(source.urls) == 1


def test_bytes_of_a_failed_request_count():
    source = Source({FIRST: [SourceError("timeout", 600)]})
    look_up(*POINT, fetch=source, max_total_bytes=1000)
    assert source.limits[1][0] == 400


def test_time_is_limited_per_request_and_per_run():
    now = [1000.0]
    source = Source({layer: [page(feature(layer))] for layer in LAYERS})

    def slow(url, **limits):
        now[0] += 19
        return source(url, **limits)

    result = look_up(*POINT, fetch=slow, clock=lambda: now[0])
    assert [timeout for _, timeout in source.limits] == [20, 20, 20, 20, 20, 20, 6]
    assert [layer["reason"] for layer in result["layers"]] == [*[None] * 7, "not_requested"]


def test_a_layer_cut_off_by_time_is_not_a_result():
    now = [0.0]
    source = Source()

    def slow(url, **limits):
        now[0] += 120
        return source(url, **limits)

    result = look_up(*POINT, fetch=slow, clock=lambda: now[0])
    assert [layer["reason"] for layer in result["layers"]] == [
        "limit_reached",
        *["not_requested"] * 7,
    ]


# Flags


def lookup_with(in_area=(), failed=(), family="nodir"):
    layers = dict(zip(YEARS, LAYERS[:4] if family == "nodir" else LAYERS[4:], strict=True))
    pages = {layers[y]: [page(feature(layers[y], fields=f))] for y, f in dict(in_area).items()}
    pages |= {layers[years]: [SourceError("timeout")] for years in failed}
    return look_up(*POINT, fetch=Source(pages))


def test_every_inconsistent_pair_is_listed():
    result = lookup_with({10: EDITION, 100: {}}, family="dir")
    assert result["flags"] == [
        {
            "code": "INCONSISTENT",
            "family": "dir",
            "in_area_years": frequent,
            "no_determination_years": rare,
        }
        for frequent, rare in [(10, 50), (10, 1000), (100, 1000)]
    ]
    states = [layer["state"] for layer in result["layers"][4:]]
    assert states == [
        "IN_PUBLISHED_AREA",
        "NO_DETERMINATION",
        "EDITION_UNKNOWN",
        "NO_DETERMINATION",
    ]


@pytest.mark.parametrize(
    ("in_area", "failed"),
    [
        ({}, ()),
        ({1000: EDITION}, ()),
        ({100: EDITION, 1000: EDITION}, ()),
        ({10: EDITION}, (50, 100, 1000)),
        ({}, (10,)),
    ],
)
def test_nested_or_unavailable_layers_are_not_flagged(in_area, failed):
    assert lookup_with(in_area, failed)["flags"] == []


def test_families_are_not_compared():
    result = lookup_with(dict.fromkeys(YEARS, EDITION))
    assert result["flags"] == []


# Report


def keys(value):
    return {key: type(item) for key, item in value.items()}


def test_report_has_exactly_the_agreed_shape():
    source = Source({FIRST: [page(feature())], LAYERS[2]: [SourceError("timeout")]})
    result = look_up(Decimal("500050.10"), POINT[1], fetch=source)
    assert keys(result) == {
        "schema": str,
        "location": dict,
        "source": dict,
        "complete": bool,
        "layers": list,
        "flags": list,
        "notes": list,
    }
    assert result["schema"] == "hazard-lookup-1"
    assert result["location"] == {
        "crs": "EPSG:3301",
        "easting": "500050.1",
        "northing": "6500050",
    }
    assert keys(result["source"]) == {"service": str, "retrieved_utc": str}
    layer = {
        "layer": str,
        "family": str,
        "family_title": str,
        "return_period_years": int,
        "state": str,
        "reason": type(None),
        "features": list,
        "edge_within_100_m": bool,
        "edge_distance_m": float,
    }
    assert keys(result["layers"][0]) == layer
    assert keys(result["layers"][1]) == {**layer, "edge_distance_m": type(None)}
    assert keys(result["layers"][2]) == {
        **layer,
        "reason": str,
        "edge_within_100_m": type(None),
        "edge_distance_m": type(None),
    }
    assert [
        (item["layer"], item["family"], item["return_period_years"]) for item in result["layers"]
    ] == list(zip(LAYERS, ["nodir"] * 4 + ["dir"] * 4, YEARS * 2, strict=True))
    assert {item["family"]: item["family_title"] for item in result["layers"]} == {
        "nodir": "Coastal flood hazard",
        "dir": "Flood hazard area (Directive 2007/60/EC)",
    }
    assert keys(result["flags"][0]) == {
        "code": str,
        "family": str,
        "in_area_years": int,
        "no_determination_years": int,
    }
    assert json.loads(to_json(result)) == result


def test_retrieval_time_is_utc():
    before = datetime.now(UTC).replace(microsecond=0)
    text = look_up(*POINT, fetch=Source())["source"]["retrieved_utc"]
    shown = datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    assert before <= shown <= datetime.now(UTC)


NOTES = [
    "NO_DETERMINATION means no published polygon was found at this point. It does not mean the "
    "place is safe or cannot flood.",
    "SOURCE_UNAVAILABLE means the source gave no usable answer. It is not a result about this "
    "place.",
    "Positional accuracy not stated.",
    "Defence treatment not verified.",
    "Edition as stated by publisher; current edition not verified.",
    "This is not an observed flood, a building prediction or an annual loss.",
    "Whether the published maps cover this place is not known.",
]


def test_notes_are_exact():
    assert look_up(*POINT, fetch=Source())["notes"] == NOTES


def test_no_request_or_shape_detail_reaches_the_report():
    source = Source({FIRST: [page(feature())]})
    text = to_json(look_up(*POINT, fetch=source))
    for detail in ("BBOX", "?", "6499900", "499900", "posList", "a.1", "6500040"):
        assert detail not in text


def test_whole_text_report():
    fields = {**EDITION, "aruanne": "\u00dcle\u202e", "toenaosus": "10 %"}
    source = Source(
        {
            LAYERS[0]: [page(feature(LAYERS[0], (0, -5, 9, 5), fields={"alus": "B"}))],
            LAYERS[2]: [SourceError("timeout")],
            LAYERS[4]: [page(feature(LAYERS[4], fields=fields))],
            LAYERS[5]: [page(feature(LAYERS[5], (-99, -99, 99, 99)))],
            LAYERS[6]: [page(feature(LAYERS[6]))],
            LAYERS[7]: [page(feature(LAYERS[7]))],
        }
    )
    result = look_up(*POINT, fetch=source)
    result["source"]["retrieved_utc"] = "2026-01-02T03:04:05Z"
    edition = "report (aruanne): Invented report; basis (alus): Invented basis"
    ending = "; probability (toenaosus): not stated"
    assert render_hazard(result) == (
        "Location: easting 500050 m, northing 6500050 m (EPSG:3301)\n"
        "Source: https://teenus.maaamet.ee/ows/yleujutusalad, retrieved 2026-01-02T03:04:05Z\n"
        "\n"
        "Coastal flood hazard\n"
        "  1 in 10 years: EDITION_UNKNOWN\n"
        "    Published area: year (aasta): not stated; report (aruanne): not stated; "
        f"basis (alus): B{ending}\n"
        "    The point is exactly on an edge of this area, which counts as in it.\n"
        "    Nearest area edge: 0.00 m away\n"
        "  1 in 50 years: NO_DETERMINATION\n"
        "    No area edge within 100 m\n"
        "    INCONSISTENT: in the area for 1 in 10 years, but not for this rarer case\n"
        "  1 in 100 years: SOURCE_UNAVAILABLE\n"
        "    Reason: timeout (the source did not answer in time)\n"
        "  1 in 1000 years: NO_DETERMINATION\n"
        "    No area edge within 100 m\n"
        "    INCONSISTENT: in the area for 1 in 10 years, but not for this rarer case\n"
        "\n"
        "Flood hazard area (Directive 2007/60/EC)\n"
        "  1 in 10 years: IN_PUBLISHED_AREA\n"
        "    Published area: year (aasta): 2019; report (aruanne): \u00dcle\\u202e; "
        "basis (alus): Invented basis; probability (toenaosus): 10 %\n"
        "    Nearest area edge: 10.00 m away\n"
        "  1 in 50 years: IN_PUBLISHED_AREA\n"
        f"    Published area: year (aasta): 2019; {edition}{ending}\n"
        "    Nearest area edge: 99.00 m away\n"
        "  1 in 100 years: IN_PUBLISHED_AREA\n"
        f"    Published area: year (aasta): 2019; {edition}{ending}\n"
        "    Nearest area edge: 10.00 m away\n"
        "  1 in 1000 years: IN_PUBLISHED_AREA\n"
        f"    Published area: year (aasta): 2019; {edition}{ending}\n"
        "    Nearest area edge: 10.00 m away\n"
        "\n"
        "Notes\n" + "".join(f"  {note}\n" for note in NOTES)
    )


@pytest.mark.parametrize(
    ("character", "shown"),
    [("&#10;", "\\n"), ("&#9;", "\\t"), ("&#133;", "\\x85"), ("\u202e", "\\u202e")],
)
def test_unprintable_characters_are_escaped_in_text_and_kept_in_json(character, shown):
    source = Source({FIRST: [page(feature(fields={**EDITION, "alus": f"a{character}b"}))]})
    result = look_up(*POINT, fetch=source)
    assert f"basis (alus): a{shown}b;" in render_hazard(result)
    assert len(json.loads(to_json(result))["layers"][0]["features"][0]["alus"]) == 3


def test_every_reason_has_an_explanation():
    assert set(hazard.REASON_TEXT) == set(REASONS)
    with pytest.raises(ValueError, match="Unknown reason code"):
        SourceError("anything else")
