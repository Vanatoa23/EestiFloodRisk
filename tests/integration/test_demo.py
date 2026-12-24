"""The command a user runs, checked end to end against arrays worked out by hand."""

import copy
import json
import subprocess
import sys
from decimal import Decimal
from importlib.resources import files
from pathlib import Path

import pytest

from eestifloodrisk.cli import main
from eestifloodrisk.scenario import load

FIXTURE = json.loads(
    (files("eestifloodrisk") / "fixtures" / "synthetic_v1.json").read_text(encoding="utf-8")
)
W, N, U = 1, 0, 255


def run(*arguments):
    return subprocess.run(
        [sys.executable, "-m", "eestifloodrisk", "demo", *map(str, arguments)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )


def result_at(x, y, *arguments):
    done = run("--x", x, "--y", y, "--format", "json", *arguments)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.fixture
def changed(tmp_path):
    """Run the demo on the fixture after one change; None deletes the field."""

    def change(path, value, *arguments):
        scenario = copy.deepcopy(FIXTURE)
        *parents, last = path.split(".")
        target = scenario
        for key in parents:
            target = target[key]
        if value is None:
            del target[last]
        else:
            target[last] = value
        file = tmp_path / "scenario.json"
        file.write_text(json.dumps(scenario), encoding="utf-8")
        return run("--scenario", file, *arguments)

    return change


def test_classes_match_the_hand_worked_arrays():
    pair = load().pair
    assert pair.reference.water.tolist() == [[W, N, N, U], [W, N, N, N], [W, N, N, N], [W, N, W, U]]
    assert pair.event.water.tolist() == [[W, U, N, N], [W, W, W, N], [W, W, W, N], [W, U, N, N]]
    assert pair.known_cells == {"reference": 14, "event": 14, "joint": 12}


@pytest.mark.parametrize(
    ("x", "y", "comparison", "category"),
    [
        (15, 25, "newly detected water candidate", "usable observation"),
        (25, 15, "newly detected water candidate", "limited evidence"),
        (5, 25, "water detected on both dates", "usable observation"),
        (25, 5, "water no longer detected", "usable observation"),
        (25, 35, "no water detected on either date", "usable observation"),
        (35, 25, "no water detected on either date", "limited evidence"),
        (15, 35, "insufficient comparison evidence", "insufficient evidence"),
        (35, 5, "insufficient comparison evidence", "insufficient evidence"),
    ],
)
def test_every_outcome_through_the_command(x, y, comparison, category):
    result = result_at(x, y)
    assert result["comparison"] == comparison
    assert result["evidence"]["category"] == category
    assert result["evidence"]["reasons"]
    assert result["notice"].startswith("SYNTHETIC")


def test_context_overlap_and_provenance():
    result = result_at(15, 25)
    assert result["gauge"]["event"]["water_level_m"] == "32.20"
    assert result["gauge"]["reference"]["water_level_m"] == "31.57"
    assert result["gauge"]["distance_m"] == 14.1
    assert result["terrain"]["height_m"] == 31.2
    assert result["building_overlap"] == {
        "footprint_m2": 200.0,
        "newly_detected_candidate_overlap_m2": 150.0,
        "of_which_threshold_sensitive_m2": 100.0,
        "of_which_not_threshold_sensitive_m2": 50.0,
        "unknown_overlap_m2": 0.0,
        "outside_coverage_m2": 0.0,
    }
    assert result["map"] == ["W?.?", "WNN.", "WNN.", "W?L?"]
    assert set(result["provenance"]["datasets"]) == {"optical", "gauge", "terrain", "building"}


def test_text_output_is_stable_plain_and_labelled():
    first, second = run(), run()
    assert first.returncode == 0
    assert first.stdout == second.stdout
    assert first.stdout == Path(__file__).with_name("expected_demo.txt").read_text(encoding="utf-8")
    assert first.stdout.isascii()
    assert max(map(len, first.stdout.splitlines())) <= 80


def test_failed_coverage_withholds_the_comparison_everywhere(changed):
    cloudy = [[9, 9, 9, 9], [6, 6, 6, 4], [6, 6, 6, 4], [6, 4, 4, 4]]
    done = changed("optical.event.scl", cloudy, "--format", "json")
    result = json.loads(done.stdout)
    assert result["evidence"]["category"] == "insufficient evidence"
    assert result["comparison"] == "insufficient comparison evidence"
    assert result["coverage"]["gate_failures"]
    assert result["map"] == ["????"] * 4
    assert result["building_overlap"]["unknown_overlap_m2"] == 200.0


def test_missing_terrain_is_reported_not_filled(changed):
    heights = copy.deepcopy(FIXTURE["terrain"]["height_m"])
    heights[3][3] = float("nan")
    done = changed("terrain.height_m", heights)
    assert done.returncode == 2  # NaN is not valid JSON
    heights[3][3] = None
    done = changed("terrain.height_m", heights)
    assert done.returncode == 0
    assert "unavailable" in done.stdout


@pytest.mark.parametrize(("valid", "available"), [(98, False), (99, True), (100, True)])
def test_terrain_gate_at_its_boundary(tmp_path, valid, available):
    scenario = copy.deepcopy(FIXTURE)
    scenario["grid"].update(rows=10, cols=10, ymax=100)
    for name in ("optical", "terrain"):
        scenario[name]["manifest"]["bounds"] = "x 0 to 100, y 0 to 100"
    for date in ("reference", "event"):
        for key, value in {
            "green_dn": 2000,
            "nir_dn": 4000,
            "scl": 4,
            "green_flagged": 0,
            "nir_flagged": 0,
        }.items():
            scenario["optical"][date][key] = [[value] * 10 for _ in range(10)]
    heights = [30.5] * valid + [None] * (100 - valid)
    scenario["terrain"]["height_m"] = [heights[i : i + 10] for i in range(0, 100, 10)]
    file = tmp_path / "scenario.json"
    file.write_text(json.dumps(scenario), encoding="utf-8")
    terrain = result_at(5, 95, "--scenario", file)["terrain"]
    assert terrain["height_m"] == (30.5 if available else None)


def test_declared_nodata_value_is_honoured(tmp_path):
    scenario = copy.deepcopy(FIXTURE)
    scenario["optical"]["manifest"]["missing_value"] = "digital number 3100"
    for date in ("reference", "event"):
        scenario["optical"][date]["nodata_dn"] = 3100
    file = tmp_path / "scenario.json"
    file.write_text(json.dumps(scenario), encoding="utf-8")
    result = result_at(25, 15, "--scenario", file)  # event green is 3100 here
    assert result["observations"]["event"]["class"] == "unknown"


def test_older_baseline_needs_no_offset_fields(tmp_path):
    scenario = copy.deepcopy(FIXTURE)
    event = scenario["optical"]["event"]
    event["processing_baseline"] = "03.01"
    del event["green_offset"], event["nir_offset"]
    file = tmp_path / "scenario.json"
    file.write_text(json.dumps(scenario), encoding="utf-8")
    result = result_at(15, 25, "--scenario", file)
    # Without an offset the event cell is (4000 - 2000) / (4000 + 2000).
    assert result["observations"]["event"]["ndwi"] == pytest.approx(1 / 3, abs=1e-6)


def test_non_latin_title_never_breaks_the_console(changed, monkeypatch):
    monkeypatch.setenv("PYTHONIOENCODING", "ascii")
    done = changed("title", "Üleujutus łódź 水")
    assert done.returncode == 0
    assert "\\u6c34" in done.stdout


def test_decimal_quantification_is_accepted(changed):
    done = changed("optical.event.quantification", 10000.0)
    assert done.returncode == 0
    assert "NDWI 0.5)" in done.stdout


def test_tiny_overlap_is_not_shown_as_zero(changed):
    done = changed("building.polygon", [[11, 21], [11.001, 21], [11.001, 22], [11, 22]])
    assert "less than 0.1 m2 with newly detected" in " ".join(done.stdout.split())


def test_unverified_station_zero_refuses_conversion_in_the_output(changed):
    done = changed("gauge.event.zero_verified", False, "--format", "json")
    event = json.loads(done.stdout)["gauge"]["event"]
    assert event["water_level_m"] is None
    assert "not verified" in event["conversion_refused"]


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        ("optical.manifest.data_kind", "real", "cannot process real data"),
        ("optical.manifest.attribution", None, "attribution"),
        ("terrain.manifest.licence_url", {"not_applicable": " "}, "licence_url"),
        ("gauge.manifest.permissions.use_locally", False, "does not permit local use"),
        ("building.manifest.permissions.publish_derived", "yes", "permissions.publish_derived"),
        ("building.manifest", None, "no manifest"),
        ("terrain.manifest.crs", "EPSG:3301", "CRS"),
        ("grid.crs", "EPSG:3301", "CRS"),
        ("gauge.manifest.units", "m", "units"),
        ("terrain.manifest.vertical_reference", "unknown", "vertical reference"),
        ("gauge.zero_reference", "unknown", "zero reference"),
        ("gauge.manifest.vertical_reference", "EH2000", "gauge vertical reference"),
        ("grid.cell_m", 8, "must be 10 m"),
        ("terrain.manifest.native_resolution", "5 m", "resolution"),
        ("grid.xmin", 10**309, "plausible size"),
        ("grid.xmin", 0.1, "wrong type"),
        ("grid.xmin", 10, "bounds"),
        ("title", "broken \ud800", "unprintable"),
        ("title", "colour \x1b[31m", "unprintable"),
        ("optical.manifest.provider", {"not_applicable": "not supplied"}, "provider"),
        ("optical.manifest.identifiers", {"not_applicable": "not supplied"}, "identifiers"),
        ("optical.manifest.observed_at", "2001-04-10", "observation times"),
        ("gauge.manifest.observed_at", "2001-04-10", "observation times"),
        ("optical.event.saturated_dn", 65536, "within 0 to 65535"),
        ("optical.event.saturated_dn", 0, "must differ"),
        ("optical.event.green_offset", -(10**6), "offsets"),
        ("terrain.manifest.missing_value", "-9999", "null"),
        ("terrain.height_m", [[30, 30, 30, -9999]] * 4, "Terrain heights"),
        ("gauge.event.stage_cm", 243.0001, "more than 3 decimals"),
        ("gauge.zero_m", 29.7701, "more than 3 decimals"),
        ("terrain.height_m", [[31.2051] * 4] * 4, "more than 3 decimals"),
        ("gauge.event.stage_cm", -999, "Station stage"),
        ("gauge.zero_m", -9999, "Station zero"),
        ("gauge.x", 1e300, "plausible size"),
        ("terrain.height_m", [[1e300] * 4] * 4, "plausible size"),
        ("building.polygon", [[0, 0], [10**400, 0], [0, 10]], "plausible size"),
        ("optical.manifest.missing_value", "digital number 4000", "missing value"),
        ("optical.event.saturated_dn", None, "saturated_dn"),
        ("optical.event.processing_baseline", None, "processing_baseline"),
        ("optical.event.processing_baseline", "03.01", "before 04.00 have none"),
        ("optical.event.processing_baseline", "\uff10\uff13.01", "must look like"),
        ("grid.cell_m", 9.5, "wrong type"),
        ("optical.event.acquired_at", "2001-05-05T09:40:00+00:60", "written like"),
        ("optical.event.acquired_at", "20010505T094000+0000", "written like"),
        ("gauge.event.date", "20010505", "written like"),
        ("optical.event.quantification", True, "wrong type"),
        ("optical.event.nir_offset", None, "nir_offset"),
        ("optical.event.green_flagged", None, "green_flagged"),
        ("optical.event.nir_flagged", None, "nir_flagged"),
        ("building.manifest.vertical_reference", "EH2000", "no heights"),
        ("optical.manifest.vertical_reference", "EH2000", "no heights"),
        ("gauge.manifest.missing_value", "-99 is missing", "missing value"),
        ("optical.manifest.note", 1.5, "unknown fields"),
        ("title", json.loads("[" * 200 + "0" + "]" * 200), "nested too deeply"),
        ("optical.event.quantification", 0, "quantification"),
        ("optical.event.acquired_at", "2001-05-05T09:40:00", "UTC offset"),
        ("optical.event.acquired_at", "0001-01-01T00:00:00+14:00", "1970 and 2100"),
        ("optical.event.acquired_at", "9999-12-31T23:59:59-14:00", "1970 and 2100"),
        ("optical.event.green_dn", [[1, 2]], "4 rows"),
        ("optical.event.scl", [[4, 4, 4, 4]] * 3 + [[4, 4, 4, 12]], "undefined classes"),
        ("gauge.event.date", "2001-05-06", "not the day"),
        ("gauge.event.stage_cm", "243", "wrong type"),
        ("building.polygon", [[0, 0], [10, 10], [10, 0], [0, 10]], "crosses"),
    ],
)
def test_invalid_input_stops_with_a_clear_message(changed, path, value, message):
    done = changed(path, value)
    assert done.returncode == 2
    assert done.stdout == ""
    assert done.stderr.startswith("Cannot give a result.")
    assert message in done.stderr
    assert "Traceback" not in done.stderr


def test_two_dates_on_one_day_are_rejected(tmp_path):
    scenario = copy.deepcopy(FIXTURE)
    scenario["optical"]["event"]["acquired_at"] = "2001-04-10T10:40:00+00:00"
    scenario["gauge"]["event"]["date"] = "2001-04-10"
    file = tmp_path / "scenario.json"
    file.write_text(json.dumps(scenario), encoding="utf-8")
    done = run("--scenario", file)
    assert done.returncode == 2
    assert "different days" in done.stderr


def test_overflowing_decimal_in_a_layer_is_rejected(tmp_path):
    text = json.dumps(FIXTURE).replace("[30.5, 31.5,", "[1e309, 31.5,")
    assert "1e309" in text
    (tmp_path / "big.json").write_text(text, encoding="utf-8")
    assert "plausible size" in run("--scenario", tmp_path / "big.json").stderr


@pytest.mark.parametrize(
    ("x", "y", "cell"),
    [
        ("15", "40.000000000000001", None),
        ("39.999999999999999", "25", (1, 3)),
        ("9.9999999999999999999", "25", (1, 0)),
        ("15", "0", None),
        ("15", "0.000000000000000000001", (3, 1)),
    ],
)
def test_coordinates_are_used_exactly_as_typed(x, y, cell):
    if cell is None:
        done = run("--x", x, "--y", y)
        assert done.returncode == 2
        assert y in done.stderr
    else:
        location = result_at(x, y)["location"]
        assert (location["row"], location["column"]) == cell
        assert (location["x"], location["y"]) == (x, y)


@pytest.mark.parametrize(
    "value",
    [
        "nan",
        "inf",
        "1e999999999",
        "0e999999999",
        "0e9999",
        "1e-999999",
        "ten",
        "",
        "15\t",
        " 15",
        "1_5",
        "\uff11\uff15",
    ],
)
def test_unusable_coordinates_are_refused(value):
    done = run(f"--x={value}")
    assert done.returncode == 2
    assert "Traceback" not in done.stderr


def test_very_narrow_footprint_keeps_its_area(tmp_path):
    text = json.dumps(FIXTURE)
    old = json.dumps(FIXTURE["building"]["polygon"])
    left = "19.999999999999999"
    assert text.count(old) == 1
    file = tmp_path / "narrow.json"
    file.write_text(text.replace(old, f"[[{left},21],[20,21],[20,22],[{left},22]]"), "utf-8")
    overlap = result_at(15, 25, "--scenario", file)["building_overlap"]
    assert overlap["newly_detected_candidate_overlap_m2"] == pytest.approx(1e-15, rel=1e-9, abs=0)


def test_stable_part_of_a_mostly_sensitive_overlap_is_not_lost(tmp_path):
    text = json.dumps(FIXTURE)
    old = json.dumps(FIXTURE["building"]["polygon"])
    left = "19.9999999999999999"
    polygon = f"[[{left},10],[30,10],[30,20],[{left},20]]"
    assert text.count(old) == 1
    file = tmp_path / "wide.json"
    file.write_text(text.replace(old, polygon), "utf-8")
    first = run("--x", 15, "--y", 25, "--format", "json", "--scenario", file)
    second = run("--x", 15, "--y", 25, "--format", "json", "--scenario", file)
    assert first.returncode == 0, first.stderr
    assert first.stdout == second.stdout
    overlap = json.loads(first.stdout)["building_overlap"]
    assert overlap["of_which_threshold_sensitive_m2"] == 100.0
    stable = overlap["of_which_not_threshold_sensitive_m2"]
    assert stable > 0
    assert stable == pytest.approx(1e-15, rel=1e-9, abs=0)
    text = " ".join(run("--scenario", file).stdout.split())
    assert "less than 0.1 m2 usable evidence, 100.0 m2 limited evidence" in text


def test_text_rounds_areas_and_json_keeps_them(changed):
    polygon = [[11, 21], [12.234, 21], [12.234, 22], [11, 22]]  # 1.234 m by 1 m
    assert "Overlap 1.2 m2 with newly detected" in " ".join(
        changed("building.polygon", polygon).stdout.split()
    )
    areas = json.loads(changed("building.polygon", polygon, "--format", "json").stdout)[
        "building_overlap"
    ]
    assert areas["footprint_m2"] == pytest.approx(1.234, abs=1e-9)
    assert areas["newly_detected_candidate_overlap_m2"] == pytest.approx(1.234, abs=1e-9)


@pytest.mark.parametrize(
    "width,expected",
    [
        ("0.000000000000000001", "less than 0.1 m2"),
        ("0.099999999999999999", "less than 0.1 m2"),
        ("0.1", "0.1 m2"),
        ("0.100000000000000001", "0.1 m2"),
        ("0.149999999999999999", "0.1 m2"),
        ("0.15", "0.2 m2"),
        ("0.150000000000000001", "0.2 m2"),
        ("0.249999999999999999", "0.2 m2"),
        ("0.25", "0.3 m2"),
    ],
)
def test_boundary_table_exact_areas(tmp_path, width, expected):
    text = json.dumps(FIXTURE)
    old = json.dumps(FIXTURE["building"]["polygon"])
    right = format(Decimal(11) + Decimal(width), "f")
    polygon = f"[[11,21],[{right},21],[{right},22],[11,22]]"
    assert text.count(old) == 1
    file = tmp_path / "boundary.json"
    file.write_text(text.replace(old, polygon), "utf-8")
    report = " ".join(run("--scenario", file).stdout.split())
    assert f"Footprint {expected}" in report
    assert f"Overlap {expected} with newly detected" in report
    assert f"{expected} usable evidence, 0.0 m2 limited evidence" in report
    overlap = json.loads(run("--scenario", file, "--format", "json").stdout)["building_overlap"]
    assert all(type(value) is float for value in overlap.values())
    assert overlap["footprint_m2"] == float(Decimal(width))


@pytest.mark.parametrize(
    ("left", "bottom", "line"),
    [
        pytest.param(21, 11, "0.0 m2 usable evidence, 0.2 m2 limited evidence", id="limited"),
        pytest.param(11, 31, "Unknown 0.2 m2 over cells", id="unknown"),
        pytest.param(41, 11, "Not covered 0.2 m2 outside", id="outside"),
    ],
)
def test_exact_half_goes_up_in_every_part(tmp_path, left, bottom, line):
    text = json.dumps(FIXTURE)
    old = json.dumps(FIXTURE["building"]["polygon"])
    top = bottom + 1
    # 0.15 m by 1 m; as a 64-bit number 0.15 lies just below the exact half.
    polygon = f"[[{left},{bottom}],[{left}.15,{bottom}],[{left}.15,{top}],[{left},{top}]]"
    assert text.count(old) == 1
    file = tmp_path / "half.json"
    file.write_text(text.replace(old, polygon), "utf-8")
    assert line in " ".join(run("--scenario", file).stdout.split())


CANDIDATE_AREA = "newly_detected_candidate_overlap_m2"
SENSITIVE_AREA = "of_which_threshold_sensitive_m2"
STABLE_AREA = "of_which_not_threshold_sensitive_m2"


@pytest.mark.parametrize(
    ("width", "height", "shown"),
    [
        ("0.099999999999999999", 1, "less than 0.1 m2"),
        ("0.1", 1, "0.1 m2"),
        ("0.100000000000000001", 1, "0.1 m2"),
        ("0.149999999999999999", 1, "0.1 m2"),
        ("0.15", 1, "0.2 m2"),
        ("0.150000000000000001", 1, "0.2 m2"),
        ("0.249999999999999999", 1, "0.2 m2"),
        ("0.25", 1, "0.3 m2"),
        ("0.250000000000000001", 1, "0.3 m2"),
        ("9.9949999999999999999", 10, "99.9 m2"),
        ("9.995", 10, "100.0 m2"),
        ("9.9950000000000000001", 10, "100.0 m2"),
    ],
)
@pytest.mark.parametrize(
    ("left", "bottom", "filled"),
    [
        pytest.param(10, 20, {CANDIDATE_AREA, STABLE_AREA}, id="usable"),
        pytest.param(20, 10, {CANDIDATE_AREA, SENSITIVE_AREA}, id="limited"),
        pytest.param(10, 30, {"unknown_overlap_m2"}, id="unknown"),
        pytest.param(40, 10, {"outside_coverage_m2"}, id="outside"),
    ],
)
def test_every_area_field_at_every_limit(
    tmp_path, capsys, left, bottom, filled, width, height, shown
):
    """One rectangle inside one cell: its area appears in the filled fields, zero elsewhere."""
    right, top = left + Decimal(width), bottom + height
    polygon = f"[[{left},{bottom}],[{right},{bottom}],[{right},{top}],[{left},{top}]]"
    text = json.dumps(FIXTURE)
    old = json.dumps(FIXTURE["building"]["polygon"])
    assert text.count(old) == 1
    file = tmp_path / "limit.json"
    file.write_text(text.replace(old, polygon), "utf-8")

    assert main(["demo", "--scenario", str(file), "--format", "json"]) == 0
    overlap = json.loads(capsys.readouterr().out)["building_overlap"]
    area = float(Decimal(width) * height)
    assert overlap == {key: area if key in {"footprint_m2", *filled} else 0.0 for key in overlap}
    assert all(type(value) is float for value in overlap.values())

    assert main(["demo", "--scenario", str(file)]) == 0
    line = " ".join(capsys.readouterr().out.split())
    part = {key: shown if key in filled else "0.0 m2" for key in overlap}
    assert (
        f"Footprint {shown} Overlap {part[CANDIDATE_AREA]} with newly detected water candidates: "
        f"{part[STABLE_AREA]} usable evidence, {part[SENSITIVE_AREA]} limited evidence "
        f"Unknown {part['unknown_overlap_m2']} over cells without evidence "
        f"Not covered {part['outside_coverage_m2']} outside the grid"
    ) in line


def test_displayed_index_stays_on_its_side_of_the_threshold(tmp_path):
    scenario = copy.deepcopy(FIXTURE)
    event = scenario["optical"]["event"]
    event.update(green_offset=65535, nir_offset=65535)
    event["green_dn"][1][1], event["nir_dn"][1][1] = 55470, 33469  # 22001 / 220009
    file = tmp_path / "scenario.json"
    file.write_text(json.dumps(scenario), encoding="utf-8")
    assert "NDWI 0.1000005)" in run("--scenario", file).stdout
    result = result_at(15, 25, "--scenario", file)
    assert result["observations"]["event"]["ndwi"] == pytest.approx(22001 / 220009, abs=1e-12)
    assert result["observations"]["event"]["ndwi"] > 0.1


def test_measurements_are_shown_without_rounding(changed):
    assert "= 32.20501 m" in changed("gauge.event.stage_cm", 243.501).stdout
    assert "31.205 m LOCAL" in changed("terrain.height_m", [[31.205] * 4] * 4).stdout


def test_large_values_keep_every_digit_in_the_text(changed):
    assert "1234.567 cm above station zero = 42.11567 m" in " ".join(
        changed("gauge.event.stage_cm", 1234.567).stdout.split()
    )
    assert "123456.7 m away" in changed("gauge.x", 123471.7, "--y", "35").stdout
    assert "1234567 m away" in changed("gauge.x", 1234582, "--y", "35").stdout


def test_contact_at_a_decimal_vertex_stays_zero(changed):
    polygon = [[9.9, 20], [10, 20], [10, 30], [9.9, 30]]  # touches the candidate cell at x = 10
    result = json.loads(changed("building.polygon", polygon, "--format", "json").stdout)
    assert result["building_overlap"]["newly_detected_candidate_overlap_m2"] == 0


@pytest.mark.parametrize("number", ["0e999999999", "0e9999", "1e309"])
def test_extreme_exponents_in_a_layer_are_rejected(tmp_path, number):
    text = json.dumps(FIXTURE).replace("[30.5, 31.5,", f"[{number}, 31.5,")
    assert number in text
    (tmp_path / "exponent.json").write_text(text, encoding="utf-8")
    done = run("--scenario", tmp_path / "exponent.json")
    assert done.returncode == 2
    assert "plausible size" in done.stderr


def test_location_and_file_problems_are_explained(tmp_path):
    outside = run("--x", 100, "--y", 5)
    assert outside.returncode == 2
    assert "outside the covered area" in outside.stderr
    assert run("--scenario", tmp_path / "none.json").returncode == 2
    (tmp_path / "long.json").write_text('{"title": ' + "1" * 5000 + "}", encoding="utf-8")
    assert "not valid JSON" in run("--scenario", tmp_path / "long.json").stderr
    (tmp_path / "bad.json").write_text("{", encoding="utf-8")
    assert "not valid JSON" in run("--scenario", tmp_path / "bad.json").stderr
