"""Integration tests for the `stage` command of eestifloodrisk.cli.

Every stage value in this module is invented by the test author (101, 203);
none of them is a real measurement.
"""

import functools
import json
from datetime import UTC, datetime

import pytest

from eestifloodrisk import stage, stage_source
from eestifloodrisk.cli import main

FIXED_NOW = datetime(2026, 12, 24, 6, 33, 28, tzinfo=UTC)

DAILY_ROWS = [
    {
        "parameter": "H",
        "startDate": "2024-03-01",
        "endDate": "2024-03-01",
        "value": 1.01,
        "unit": "m",
    },
    {
        "parameter": "H",
        "startDate": "2024-03-02",
        "endDate": "2024-03-02",
        "value": 2.03,
        "unit": "m",
    },
]

EXPECTED_DAILY_REPORT = (
    "OFFICIAL MEASUREMENTS. One river gauge. Not a flood map, a depth or a forecast.\n"
    "\n"
    "Station:   Tartu, Emajõgi\n"
    "Series:    Daily mean water level, cm above the station zero\n"
    "Period:    2024-03-01 to 2024-03-02\n"
    "Day:       Not documented by the agency. In 2024 the daily values lie within "
    "0.5 cm of the mean of the hourly values stamped 01:00 to 24:00 UTC\n"
    "\n"
    "Expected:  2\n"
    "Reported:  2\n"
    "Unchecked: 0\n"
    "Withheld:  0\n"
    "Missing:   0\n"
    "\n"
    "Lowest:    101 cm on 2024-03-01\n"
    "Highest:   203 cm on 2024-03-02\n"
    "\n"
    "Height above sea level: not given. The station zero is not verified for "
    "these dates, so stage cannot be converted to a height above sea level.\n"
    "\n"
    "Source:    Estonian Environment Agency (Keskkonnaagentuur), "
    "Ajaloolised vaatlusandmed, retrieved 2026-12-24, CC BY 4.0, "
    "changed: selected, checked and expressed in cm\n"
    "Address:   https://estmodel.envir.ee/stations/SJA7331000/measurements"
    "?parameter=H&start-year=2024&end-year=2024\n"
    "Limits:    One station. Not a flood extent, depth or height above sea level. "
    "The response does not name the station; the station comes from the request.\n"
)


@pytest.fixture
def fake_source(monkeypatch):
    calls = []
    payload = json.dumps(DAILY_ROWS, ensure_ascii=False).encode("utf-8")

    def fake_download(url):
        calls.append(url)
        return payload

    monkeypatch.setattr(
        "eestifloodrisk.cli.fetch",
        functools.partial(stage_source.fetch, download=fake_download, now=FIXED_NOW),
    )
    return calls


def run_fetch(tmp_path, capsys, fake_source):
    path = tmp_path / "stage.json"
    code = main(
        [
            "stage",
            "fetch",
            "daily",
            "--first",
            "2024-03-01",
            "--last",
            "2024-03-02",
            "--save",
            str(path),
        ]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert out == "Saved 2 of 2 daily readings.\n"
    return path


def test_fetch_then_show_text(tmp_path, capsys, fake_source):
    path = run_fetch(tmp_path, capsys, fake_source)
    assert main(["stage", "show", str(path)]) == 0
    assert capsys.readouterr().out == EXPECTED_DAILY_REPORT


def test_show_json(tmp_path, capsys, fake_source):
    path = run_fetch(tmp_path, capsys, fake_source)
    assert main(["stage", "show", str(path), "--format", "json"]) == 0
    out = capsys.readouterr().out
    assert out.isascii()
    data = json.loads(out)
    assert data == stage.normalise(stage_source.load_record(path))
    assert data["data_kind"] == "official"
    assert data["series"] == "daily"
    assert data["counts"]["expected"] == 2


def test_show_same_file_twice_identical(tmp_path, capsys, fake_source):
    path = run_fetch(tmp_path, capsys, fake_source)
    assert main(["stage", "show", str(path)]) == 0
    first = capsys.readouterr().out
    assert main(["stage", "show", str(path)]) == 0
    assert capsys.readouterr().out == first


def assert_refusal(capsys, code):
    assert code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    lines = captured.err.strip().splitlines()
    assert len(lines) == 1
    assert lines[0].startswith("Cannot give a result.")


def test_bad_day_text(tmp_path, capsys, fake_source):
    path = tmp_path / "stage.json"
    code = main(
        [
            "stage",
            "fetch",
            "daily",
            "--first",
            "2024-3-1",
            "--last",
            "2024-03-02",
            "--save",
            str(path),
        ]
    )
    assert_refusal(capsys, code)


def test_year_2025_refused(tmp_path, capsys, fake_source):
    path = tmp_path / "stage.json"
    code = main(
        [
            "stage",
            "fetch",
            "daily",
            "--first",
            "2025-01-01",
            "--last",
            "2025-01-02",
            "--save",
            str(path),
        ]
    )
    assert_refusal(capsys, code)


def test_missing_file_refused(tmp_path, capsys, fake_source):
    code = main(["stage", "show", str(tmp_path / "nope.json")])
    assert_refusal(capsys, code)


def test_demo_still_works(capsys):
    assert main(["demo"]) == 0
    assert capsys.readouterr().out != ""


@pytest.mark.parametrize(
    "arguments",
    [
        [],
        ["fetch"],
        ["fetch", "daily"],
        ["fetch", "weekly", "--first", "2024-03-01", "--last", "2024-03-01", "--save", "x"],
        ["show"],
        ["show", "x", "--format", "csv"],
        ["show", "x", "--unknown", "two\nlines"],
        ["show", "two\nlines.json"],
    ],
)
def test_every_stage_argument_error_is_one_line(capsys, arguments):
    try:
        code = main(["stage", *arguments])
    except SystemExit as stop:
        code = stop.code
    shown = capsys.readouterr()
    assert code == 2
    assert shown.out == ""
    assert shown.err.startswith("Cannot give a result. ")
    assert shown.err.count("\n") == 1
    assert shown.err.endswith("\n")


def test_hourly_report_with_missing_hours(tmp_path, capsys, monkeypatch):
    def row(hour, value):
        return {
            "jaam_kood": 41025,
            "jaam_nimi": "Tartu",
            "veekogu_nimi": "Emajõgi",
            "timeline_ts_utc": f"2024-07-01T{hour:02d}:00:00",
            "timeline_ts_local": f"2024-07-01T{hour + 3:02d}:00:00",
            "aegrida_nimi": "WL avg",
            "vaartus": value,
        }

    answer = json.dumps([row(0, 101), row(1, None), row(2, 202.5)]).encode()
    monkeypatch.setattr(
        "eestifloodrisk.cli.fetch",
        functools.partial(stage_source.fetch, download=lambda url: answer, now=FIXED_NOW),
    )
    path = str(tmp_path / "hourly.json")
    period = ["--first", "2024-07-01", "--last", "2024-07-01"]
    assert main(["stage", "fetch", "hourly", *period, "--save", path]) == 0
    assert capsys.readouterr().out == "Saved 2 of 24 hourly readings.\n"
    assert main(["stage", "show", path]) == 0
    report = capsys.readouterr().out
    assert report.startswith(
        "OFFICIAL MEASUREMENTS. One river gauge. Not a flood map, a depth or a forecast.\n"
        "\n"
        "Station:   Tartu, Emajõgi\n"
        "Series:    Hourly mean water level, cm above the station zero\n"
        "Period:    2024-07-01 to 2024-07-01\n"
        "Day:       UTC calendar day of the time stamp\n"
        "\n"
        "Expected:  24\n"
        "Reported:  2\n"
        "Unchecked: 0\n"
        "Withheld:  0\n"
        "Missing:   22\n"
        "First missing: 2024-07-01T01:00:00+00:00\n"
        "\n"
        "Lowest:    101 cm at 2024-07-01T00:00:00+00:00\n"
        "Highest:   202.5 cm at 2024-07-01T02:00:00+00:00\n"
        "\n"
        "Height above sea level: not given. "
    )
