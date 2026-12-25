"""The river command as a user runs it, on an invented outline."""

import hashlib
import json
import subprocess
import sys

import pytest

from eestifloodrisk import cli, river
from eestifloodrisk.manifest import REQUIRED
from eestifloodrisk.projection import Projected

LONGITUDE, LATITUDE = "26.7261808", "58.3800219"  # easting 659442.74, northing 6474301.30
ARGUMENTS = ["river", "--lon", LONGITUDE, "--lat", LATITUDE, "--manifest"]
ATTRIBUTION = (
    "Estonian Topographic Database (ETAK), Republic of Estonia Land and Spatial Development "
    "Board, extracted 24 December 2026"
)
SRS = "urn:ogc:def:crs:EPSG::3301"
SECRET = "Saladus"  # stands for anything private; no message may repeat it


def rectangle(west, south=6474000, east=660000, north=6474600):
    corners = [(west, south), (east, south), (east, north), (west, north), (west, south)]
    return " ".join(f"{northing} {easting}" for easting, northing in corners)


def collection(positions, name="Emajõgi", codes=("VEE0000001",), matched=None, srs=SRS):
    members = "".join(
        f"<wfs:member><etak:e_203_vooluveekogu_a><etak:nimetus>{name}</etak:nimetus>"
        f"<etak:kkr_kood>{code}</etak:kkr_kood><etak:shape>"
        f'<gml:Polygon srsName="{srs}"><gml:exterior><gml:LinearRing><gml:posList>{positions}'
        "</gml:posList></gml:LinearRing></gml:exterior></gml:Polygon></etak:shape>"
        "</etak:e_203_vooluveekogu_a></wfs:member>"
        for code in codes
    )
    return (
        '<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs/2.0" '
        'xmlns:gml="http://www.opengis.net/gml/3.2" xmlns:etak="ee.maaamet.etak" '
        f'numberMatched="{matched or len(codes)}" numberReturned="{len(codes)}">'
        f"{members}</wfs:FeatureCollection>"
    )


def write(folder, text, **changes):
    data = text.encode("utf-8")
    (folder / "outline.xml").write_bytes(data)
    content = {
        **{field: "invented for this test" for field in REQUIRED},
        "data_kind": "official_extract",
        "crs": "EPSG:3301",
        "units": "m",
        "retrieved_at": "2026-12-24",
        "edition": "unknown",
        "licence_url": "https://geoportaal.maaruum.ee/opendata-licence",
        "attribution": ATTRIBUTION,
        "permissions": {"use_locally": True, "redistribute_source": True, "publish_derived": True},
        "query": {
            "service": "WFS",
            "version": "2.0.0",
            "request": "GetFeature",
            "typenames": "etak:e_203_vooluveekogu_a",
            "bbox_northing_easting": [6473300, 658440, 6475300, 660440],
            "count": 1000,
        },
        "file": "outline.xml",
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        **changes,
    }
    path = folder / "manifest.json"
    path.write_text(json.dumps(content), encoding="utf-8")
    return path


def run(*arguments):
    return subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "eestifloodrisk", *map(str, arguments)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )


def answer(line, longitude=LONGITUDE, latitude=LATITUDE, place="659442.74 m, northing 6474301.30"):
    return (
        f"longitude {longitude}, latitude {latitude} (WGS 84, decimal degrees)\n"
        f"easting {place} m (EPSG:3301, L-EST97)\n"
        "River: Emajõgi, as mapped in the Estonian Topographic Database\n"
        f"{line}\n"
        "This is a distance on a map. It says nothing about water on any date or about flooding.\n"
        "Only map shapes named Emajõgi are used. Other water is ignored.\n"
        "The accuracy of the outline is not known. The position is accurate to about 1 m at best.\n"
        "The shapes were edited in 2025 and 2026. Development use only.\n"
        f"Source: {ATTRIBUTION}\n"
        "Licence: https://geoportaal.maaruum.ee/opendata-licence\n"
    )


def test_whole_answer_in_a_process_of_its_own(tmp_path):
    done = run(*ARGUMENTS, write(tmp_path, collection(rectangle(659500))))
    assert (done.returncode, done.stderr) == (0, "")
    # The river begins at easting 659500, which is 57.26 m away.
    assert done.stdout == answer("Distance: 57 m to the nearest part of the mapped river outline.")
    for word in ("flood risk", "safe", "dry", "probability"):
        assert word not in done.stdout.lower()


@pytest.mark.parametrize(
    ("text", "easting", "line"),
    [
        (
            collection(rectangle(659000)),
            659442.0,
            "Distance: 0 m. The place is inside or on the mapped river outline.",
        ),
        (
            collection(rectangle(659000), matched=9),
            659442.0,
            "Distance: 0 m. The place is inside or on the mapped river outline.",
        ),
        (
            collection(rectangle(659500)),
            659499.75,
            "Distance: less than 1 m to the nearest part of the mapped river outline.",
        ),
        (
            collection(rectangle(659500)),
            659499.5,
            "Distance: 1 m to the nearest part of the mapped river outline.",
        ),
        (
            collection(rectangle(659500)),
            658500.25,
            "Distance: at most 1000 m. A nearer part may lie outside the extract.",
        ),
        (
            collection(rectangle(659500), matched="unknown"),
            659499.75,
            "Distance: at most 1 m. A nearer part may be missing from the extract.",
        ),
        (
            collection(rectangle(659500), matched=9),
            658500.25,
            "Distance: at most 1000 m. A nearer part may be missing from the extract.",
        ),
    ],
)
def test_every_kind_of_answer(tmp_path, monkeypatch, capsys, text, easting, line):
    monkeypatch.setattr(river, "to_projected", lambda *_: Projected(easting, 6474300.0))
    assert cli.main([*ARGUMENTS, str(write(tmp_path, text))]) == 0
    shown = capsys.readouterr()
    assert shown.err == ""
    assert shown.out == answer(line, place=f"{easting:.2f} m, northing 6474300.00")


def test_longitude_and_latitude_are_shown_as_given(tmp_path, capsys):
    path = str(write(tmp_path, collection(rectangle(659000))))
    assert cli.main(["river", "--lat", "583.8e-1", "--lon", "26.7200", "--manifest", path]) == 0
    assert capsys.readouterr().out.startswith("longitude 26.72, latitude 58.38 (WGS 84")


# --- No answer ---

GOOD = rectangle(659000)
CASES = {
    "manifest_invalid": (collection(GOOD), {"title": "", "provider": SECRET}),
    "file_unreadable": (collection(GOOD), {"file": f"{SECRET}.xml"}),
    "file_changed": (collection(GOOD), {"sha256": "ab" * 32}),
    "limit_reached": (collection(f"{SECRET * 6} 659000"), {}),
    "not_valid_xml": (f"<{SECRET}>", {}),
    "unexpected_structure": (f"<{SECRET}/>", {}),
    "wrong_coordinate_system": (collection(GOOD, srs=SECRET), {}),
    "unsupported_geometry": (collection(GOOD).replace("LinearRing", SECRET), {}),
    "invalid_geometry": (collection(f"{SECRET} 659000"), {}),
    "river_not_found": (collection(GOOD, name=SECRET), {}),
    "river_code_conflict": (collection(GOOD, codes=(SECRET, "B2")), {}),
    "not_matching_query": (collection(rectangle(659000, 6480000, 660000, 6480100)), {}),
}


def test_every_reason_has_the_message_of_the_contract():
    assert set(CASES) | {"position_unusable", "outside_pilot", "manifest_unreadable"} == set(
        river.MESSAGES
    )
    assert river.MESSAGES == {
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
        "unsupported_geometry": "The river outline uses a kind of shape this program does not "
        "read.",
        "invalid_geometry": "The river outline is not a valid shape.",
        "river_not_found": "The outline file contains no water body named Emajõgi.",
        "river_code_conflict": "The parts named Emajõgi do not carry one common river code.",
        "not_matching_query": "The river outline does not touch the area the file should cover.",
    }


@pytest.mark.parametrize("reason", CASES)
def test_a_refused_file_gives_only_the_fixed_message(tmp_path, capsys, reason):
    folder = tmp_path / SECRET
    folder.mkdir()
    text, changes = CASES[reason]
    assert cli.main([*ARGUMENTS, str(write(folder, text, **changes))]) == 2
    shown = capsys.readouterr()
    assert shown.out == ""
    assert shown.err == f"Cannot give a result. {river.MESSAGES[reason]}\n"


@pytest.mark.parametrize(
    ("longitude", "latitude", "reason"),
    [
        ("58.38", "26.72", "position_unusable"),
        ("10", "58.38", "position_unusable"),
        ("26.72", "61", "position_unusable"),
        ("24.75", "59.44", "outside_pilot"),
        ("26.8", "58.38", "outside_pilot"),
        (LONGITUDE, LATITUDE, "manifest_unreadable"),
    ],
)
def test_the_place_is_checked_before_any_file(tmp_path, longitude, latitude, reason):
    # The manifest does not exist, so an earlier look at it would give another reason.
    missing = tmp_path / SECRET / "none.json"
    done = run("river", "--lon", longitude, "--lat", latitude, "--manifest", missing)
    assert (done.returncode, done.stdout) == (2, "")
    assert done.stderr == f"Cannot give a result. {river.MESSAGES[reason]}\n"


@pytest.mark.parametrize("error", [ArithmeticError, OverflowError, ZeroDivisionError])
def test_a_failed_conversion_gives_the_fixed_message(tmp_path, monkeypatch, capsys, error):
    def fail(*_):
        raise error(SECRET)

    monkeypatch.setattr(river, "to_projected", fail)
    assert cli.main([*ARGUMENTS, str(tmp_path / "none.json")]) == 2
    shown = capsys.readouterr()
    assert shown.out == ""
    assert shown.err == f"Cannot give a result. {river.MESSAGES['position_unusable']}\n"


@pytest.mark.parametrize(
    ("easting", "northing", "inside"),
    [
        (658440.0, 6474300.0, True),
        (659440.0, 6473300.0, True),
        (660439.996, 6475299.996, True),
        (658439.996, 6474300.0, False),
        (660440.0, 6474300.0, False),
        (659440.0, 6475300.0, False),
        (659440.0, 6473299.996, False),
    ],
)
def test_edges_of_the_pilot_square(tmp_path, monkeypatch, capsys, easting, northing, inside):
    monkeypatch.setattr(river, "to_projected", lambda *_: Projected(easting, northing))
    opened, outline = [], river.read_outline(collection(GOOD).encode("utf-8"))
    monkeypatch.setattr(river, "load_outline", lambda path: opened.append(path) or outline)
    code = cli.main([*ARGUMENTS, str(tmp_path / "manifest.json")])
    shown = capsys.readouterr()
    assert (code, len(opened)) == ((0, 1) if inside else (2, 0))
    if not inside:
        assert shown.err == f"Cannot give a result. {river.MESSAGES['outside_pilot']}\n"


@pytest.mark.parametrize("option", ["--lon", "--lat"])
@pytest.mark.parametrize("value", ["26,72", "nan", SECRET, "1e10", "26." + "1" * 31, ""])
def test_a_bad_number_is_not_repeated(option, value):
    values = {"--lon": LONGITUDE, "--lat": LATITUDE, option: value}
    done = run("river", *(part for pair in values.items() for part in pair), "--manifest", SECRET)
    assert (done.returncode, done.stdout) == (2, "")
    assert done.stderr.startswith("usage: eestifloodrisk river ")
    assert done.stderr.endswith(
        f"\neestifloodrisk river: error: argument {option}: is not a usable number, such as 26.7\n"
    )


@pytest.mark.parametrize("missing", ["--lon", "--lat", "--manifest"])
def test_all_three_arguments_are_required(capsys, missing):
    values = {"--lon": LONGITUDE, "--lat": LATITUDE, "--manifest": "x"}
    del values[missing]
    with pytest.raises(SystemExit) as stopped:
        cli.main(["river", *(part for pair in values.items() for part in pair)])
    shown = capsys.readouterr()
    assert (stopped.value.code, shown.out) == (2, "")
    assert shown.err.endswith(f"error: the following arguments are required: {missing}\n")


def test_help_can_be_shown_on_a_console_with_few_characters(capsys):
    for arguments in (["--help"], ["river", "--help"]):
        with pytest.raises(SystemExit) as stopped:
            cli.main(arguments)
        assert stopped.value.code == 0
        assert capsys.readouterr().out.isascii()
