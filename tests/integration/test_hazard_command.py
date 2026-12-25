"""The hazard command: its live gate, output and exit codes. No test uses the network."""

import json
import os
import socket
import subprocess
import sys
from urllib.parse import parse_qs, urlsplit

import pytest

from eestifloodrisk import cli, hazard
from eestifloodrisk.hazard import Reply, SourceError

PLACE = ("--easting", "500050", "--northing", "6500050")
NOT_LIVE = (
    "Cannot give a result. This command would send the approximate location (a 300 m box) to "
    "teenus.maaamet.ee. Nothing was sent. Add --live to allow it.\n"
)
SWITCHED_OFF = (
    "Cannot give a result. Live use is switched off until the project owner approves it. "
    "Nothing was sent.\n"
)
NO_ANSWER = "Cannot give a result. The source gave no usable answer for any layer.\n"


def run(*arguments, **options):
    return subprocess.run(
        [sys.executable, "-m", "eestifloodrisk", "hazard", *arguments],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        **options,
    )


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*_, **__):
        raise AssertionError("a test tried to use the network")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


def never(*_, **__):
    raise AssertionError("fetch was called")


def answer(url, **_):
    """Every layer holds one square around the place."""
    name = parse_qs(urlsplit(url).query)["TYPENAMES"][0].removeprefix("ms:")
    ring = "6500000 500000 6500000 500100 6500100 500100 6500100 500000 6500000 500000"
    text = (
        '<w:FeatureCollection xmlns:w="http://www.opengis.net/wfs/2.0" '
        'xmlns:g="http://www.opengis.net/gml/3.2" xmlns:t="http://example.org/invented" '
        f'numberMatched="1" numberReturned="1"><w:member><t:{name}>'
        "<t:aasta>2019</t:aasta><t:aruanne>\u00dcleujutus \u2603</t:aruanne><t:alus>B</t:alus>"
        '<t:shape><g:Polygon srsName="urn:ogc:def:crs:EPSG::3301"><g:exterior><g:LinearRing>'
        f"<g:posList>{ring}</g:posList></g:LinearRing></g:exterior></g:Polygon></t:shape>"
        f"</t:{name}></w:member></w:FeatureCollection>"
    )
    return Reply(200, "text/xml", text.encode())


@pytest.fixture
def approved(monkeypatch):
    monkeypatch.setattr(hazard, "LIVE_APPROVED", True)


# Gate, as shipped


@pytest.mark.parametrize("fetch", [None, never])
@pytest.mark.parametrize(
    ("arguments", "message"),
    [((), NOT_LIVE), (("--live",), SWITCHED_OFF), (("--live", "--format", "json"), SWITCHED_OFF)],
)
def test_the_gate_is_closed(capsys, fetch, arguments, message):
    assert cli.main(["hazard", *PLACE, *arguments], fetch=fetch) == 2
    assert capsys.readouterr() == ("", message)


def test_the_gate_is_closed_in_the_installed_program():
    for name in ("LIVE_APPROVED", "EESTIFLOODRISK_LIVE_APPROVED", "EESTIFLOODRISK_LIVE"):
        done = run(*PLACE, "--live", env={**os.environ, name: "1"})
        assert (done.returncode, done.stdout, done.stderr) == (2, "", SWITCHED_OFF)
    done = run(*PLACE)
    assert (done.returncode, done.stdout, done.stderr) == (2, "", NOT_LIVE)


def test_live_is_needed_even_after_approval(capsys, approved):
    assert cli.main(["hazard", *PLACE], fetch=never) == 2
    assert capsys.readouterr() == ("", NOT_LIVE)


# The position is checked first, so its message wins over both gates.
@pytest.mark.parametrize("live", [(), ("--live",)])
@pytest.mark.parametrize(
    ("easting", "northing", "message"),
    [
        ("6500050", "500050", "look swapped"),
        ("100", "6500050", "outside the accepted area"),
        ("500050", "6670000.000000000000000000000000000001", "outside the accepted area"),
        ("250000", "6300000", "outside the accepted area"),
    ],
)
def test_unusable_places_are_refused_first(capsys, live, easting, northing, message):
    arguments = ["hazard", "--easting", easting, "--northing", northing, *live]
    assert cli.main(arguments, fetch=never) == 2
    shown = capsys.readouterr()
    assert shown.out == ""
    assert shown.err.startswith("Cannot give a result. ")
    assert message in shown.err


def test_failed_conversion_gives_a_reason(monkeypatch, capsys, approved):
    def fail(*_):
        raise ArithmeticError("internal detail")

    monkeypatch.setattr(hazard, "to_geographic", fail)
    assert cli.main(["hazard", *PLACE, "--live"], fetch=never) == 2
    assert capsys.readouterr() == (
        "",
        "Cannot give a result. The program could not convert this position.\n",
    )


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ((), "the following arguments are required: --easting, --northing"),
        (PLACE[:2], "the following arguments are required: --northing"),
        (("--easting", "nan", *PLACE[2:]), "is not a number"),
        (("--easting", "500050." + "1" * 31, *PLACE[2:]), "more than 30 decimals"),
        ((*PLACE, "--format", "xml"), "invalid choice"),
        *(
            ((*PLACE, "--max-mb", size), "is not a whole number from 1 to 20.")
            for size in ("0", "21", "1.5", "1_0", "+5", "05", "", "\u0665")
        ),
        ((*PLACE, "--liv"), "unrecognized arguments: --liv"),
        ((*PLACE, "--yes"), "unrecognized arguments: --yes"),
    ],
)
def test_unreadable_arguments(capsys, arguments, message):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["hazard", *arguments], fetch=never)
    assert stopped.value.code == 2
    shown = capsys.readouterr()
    assert shown.out == ""
    assert message in shown.err


# With an approved gate and an invented source


def test_complete_answer(capsys, approved):
    assert cli.main(["hazard", *PLACE, "--live"], fetch=answer) == 0
    shown = capsys.readouterr()
    assert shown.err == ""
    assert shown.out.startswith("Location: easting 500050 m, northing 6500050 m (EPSG:3301)\n")
    assert shown.out.count("IN_PUBLISHED_AREA") == 8
    assert shown.out.endswith("Whether the published maps cover this place is not known.\n")


def test_json_answer(capsys, approved):
    assert cli.main(["hazard", *PLACE, "--live", "--format", "json"], fetch=answer) == 0
    shown = capsys.readouterr()
    assert shown.err == ""
    result = json.loads(shown.out)
    assert result["schema"] == "hazard-lookup-1"
    assert result["complete"] is True
    assert result["layers"][0]["features"][0]["aruanne"] == "\u00dcleujutus \u2603"
    assert result["layers"][0]["edge_distance_m"] == 50


def test_one_usable_layer_is_a_result(capsys, approved):
    def partly(url, **limits):
        if "yua_dir_toenaosus_1_1000_" in url:
            return answer(url, **limits)
        raise SourceError("timeout")

    assert cli.main(["hazard", *PLACE, "--live", "--format", "json"], fetch=partly) == 0
    shown = capsys.readouterr()
    assert shown.err == ""
    assert json.loads(shown.out)["complete"] is False


@pytest.mark.parametrize("shape", ["text", "json"])
def test_no_usable_layer_still_prints_the_report(capsys, approved, shape):
    def broken(url, **_):
        return Reply(200, "text/xml", f"<x>{url.replace('&', ' ')} private text</x>".encode())

    assert cli.main(["hazard", *PLACE, "--live", "--format", shape], fetch=broken) == 2
    shown = capsys.readouterr()
    assert shown.err == NO_ANSWER
    assert shown.out.count("SOURCE_UNAVAILABLE") == 9  # eight layers and a note
    assert shown.out.count("unexpected_structure") == 8
    assert "private text" not in shown.out
    assert "BBOX" not in shown.out


@pytest.mark.parametrize(
    ("arguments", "first_limit"), [((), 10_000_000), (("--max-mb", "3"), 3_000_000)]
)
def test_download_limit_reaches_the_requests(capsys, approved, arguments, first_limit):
    limits = []

    def fetch(url, *, max_bytes, timeout):
        limits.append(max_bytes)
        return answer(url)

    assert cli.main(["hazard", *PLACE, "--live", *arguments], fetch=fetch) == 0
    assert limits[0] == first_limit


def test_the_default_fetch_is_the_guarded_one(monkeypatch, capsys, approved):
    monkeypatch.setattr(hazard, "fetch_https", answer)
    assert cli.main(["hazard", *PLACE, "--live"]) == 0
    assert "IN_PUBLISHED_AREA" in capsys.readouterr().out


def test_nothing_is_written_to_disk(monkeypatch, capsys, approved, tmp_path):
    monkeypatch.chdir(tmp_path)
    opened = []

    def watch(event, arguments):
        if watching and event == "open" and any(c in str(arguments[1]) for c in "wax+"):
            opened.append(arguments[0])

    watching = True
    sys.addaudithook(watch)
    try:
        assert cli.main(["hazard", *PLACE, "--live"], fetch=answer) == 0
    finally:
        watching = False
    assert opened == []
    assert list(tmp_path.iterdir()) == []


def test_help_says_that_it_is_switched_off(capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["hazard", "--help"])
    assert stopped.value.code == 0
    text = " ".join(capsys.readouterr().out.split())
    assert "switched off until the project owner approves it" in text
