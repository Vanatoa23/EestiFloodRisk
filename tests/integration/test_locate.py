"""The coordinate command as a user runs it."""

import subprocess
import sys

import pytest

from eestifloodrisk import cli
from eestifloodrisk.projection import Projected


def run(*arguments):
    return subprocess.run(
        [sys.executable, "-m", "eestifloodrisk", "locate", *arguments],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )


def test_prints_both_positions_with_named_axes_and_limits():
    done = run("--lon", "26.7261808", "--lat", "58.3800219")
    assert done.returncode == 0, done.stderr
    assert done.stderr == ""
    for text in (
        "longitude 26.7261808",
        "latitude 58.3800219",
        "easting 659442.74 m",
        "northing 6474301.30 m",
        "WGS 84",
        "EPSG:3301",
        "about a metre",
        "nothing about water",
    ):
        assert text in done.stdout


def test_option_order_does_not_matter():
    assert run("--lat", "58.38", "--lon", "26.72").stdout == (
        run("--lon", "26.72", "--lat", "58.38").stdout
    )


@pytest.mark.parametrize(
    ("longitude", "latitude", "reason"),
    [
        ("58.38", "26.72", "longitude first"),
        ("10", "58.38", "outside"),
        ("26.72", "61", "outside"),
        ("29.00000000000000000000000001", "58", "outside"),
        ("-26.72", "58.38", "outside"),
        ("nan", "58.38", "not a number"),
        ("26,72", "58.38", "not a number"),
    ],
)
def test_unusable_input_gives_a_reason_and_no_position(longitude, latitude, reason):
    done = run("--lon", longitude, "--lat", latitude)
    assert done.returncode == 2
    assert done.stdout == ""
    assert reason in done.stderr
    assert "Traceback" not in done.stderr


@pytest.mark.parametrize("arguments", [(), ("--lon", "26.72"), ("--lat", "58.38")])
def test_both_coordinates_are_required(arguments):
    done = run(*arguments)
    assert done.returncode == 2
    assert "required" in done.stderr


LIMITS = """\
WGS 84 and the Estonian system are treated as identical, which can shift the position by about a \
metre.
This only converts coordinates. It says nothing about water or flooding.
"""
INSIDE = """\
Coverage: inside the pilot area
Flood answer: insufficient evidence
Reason: no accepted gauge record
Reason: no accepted historical flood outline
"""
OUTSIDE = "Coverage: outside the pilot area\n"
WARNING = "Warning: within 2 m of the pilot edge; position uncertainty could change this answer\n"
ACCURACY = "Position accuracy: about 1 m at best\n"


def test_whole_answer_inside_the_pilot_area():
    done = run("--lon", "26.7261808", "--lat", "58.3800219")
    assert (done.returncode, done.stderr) == (0, "")
    assert done.stdout == (
        "longitude 26.7261808, latitude 58.3800219 (WGS 84, decimal degrees)\n"
        "easting 659442.74 m, northing 6474301.30 m (EPSG:3301, L-EST97)\n"
        + LIMITS
        + INSIDE
        + ACCURACY
    )


def test_whole_answer_outside_the_pilot_area():
    done = run("--lon", "24.75", "--lat", "59.44")
    assert (done.returncode, done.stderr) == (0, "")
    assert done.stdout == (
        "longitude 24.75, latitude 59.44 (WGS 84, decimal degrees)\n"
        "easting 542555.36 m, northing 6589368.18 m (EPSG:3301, L-EST97)\n"
        + LIMITS
        + OUTSIDE
        + ACCURACY
    )


# The second and third places print as 658440.00 and 660440.00, on the other side of the edge.
@pytest.mark.parametrize(
    ("easting", "coverage"),
    [
        (658441.0, INSIDE + WARNING),
        (658439.996, OUTSIDE + WARNING),
        (660439.996, INSIDE + WARNING),
        (658442.004, INSIDE),
        (660442.004, OUTSIDE),
    ],
)
def test_coverage_uses_the_unrounded_position(monkeypatch, capsys, easting, coverage):
    monkeypatch.setattr(cli, "to_projected", lambda *_: Projected(easting, 6474300.0))
    assert cli.main(["locate", "--lon", "26.72", "--lat", "58.38"]) == 0
    shown = capsys.readouterr()
    assert shown.err == ""
    assert shown.out.split(LIMITS)[1] == coverage + ACCURACY


@pytest.mark.parametrize("error", [ArithmeticError, OverflowError, ZeroDivisionError])
def test_failed_conversion_gives_a_reason_and_no_position(monkeypatch, capsys, error):
    def fail(*_):
        raise error("internal detail")

    monkeypatch.setattr(cli, "to_projected", fail)
    assert cli.main(["locate", "--lon", "26.72", "--lat", "58.38"]) == 2
    shown = capsys.readouterr()
    assert shown.out == ""
    assert shown.err == "Cannot give a result. The program could not convert this position.\n"


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (("--lon",), "argument --lon: expected one argument"),
        (("--lon", "-1e3", "--lat", "58"), "argument --lon: expected one argument"),
        (
            ("--lat", "26,72", "--lon", "nan"),
            "argument --lat: '26,72' is not a number of a plausible size, such as 15 or 15.5.",
        ),
        (("--lon", "1e10"), "argument --lon: '1e10' is not a number of a plausible size."),
        (
            ("--lon", "26." + "1" * 50),
            f"argument --lon: '26.{'1' * 37}' has more than 30 decimals.",
        ),
        ((), "the following arguments are required: --lon, --lat"),
        (("--lon", "26.72"), "the following arguments are required: --lat"),
    ],
)
def test_unreadable_arguments_name_the_first_problem(arguments, message):
    done = run(*arguments)
    assert (done.returncode, done.stdout) == (2, "")
    assert done.stderr.startswith("usage: eestifloodrisk locate ")
    assert done.stderr.endswith(f"\neestifloodrisk locate: error: {message}\n")


def test_unknown_option_is_refused():
    done = run("--lon", "26.72", "--lat", "58.38", "--depth", "1")
    assert (done.returncode, done.stdout) == (2, "")
    assert done.stderr.endswith("\neestifloodrisk: error: unrecognized arguments: --depth 1\n")


@pytest.mark.parametrize(
    ("longitude", "latitude", "message"),
    [
        (
            "58.38",
            "26.72",
            "The two values look swapped: longitude 58.38, latitude 26.72. "
            "Give longitude first, then latitude.",
        ),
        (
            "10",
            "58.38",
            "The place (longitude 10, latitude 58.38) is outside the accepted area: "
            "longitude 20 to 29 and latitude 57 to 60.",
        ),
    ],
)
def test_refused_places_keep_their_exact_message(longitude, latitude, message):
    done = run("--lon", longitude, "--lat", latitude)
    assert (done.returncode, done.stdout) == (2, "")
    assert done.stderr == f"Cannot give a result. {message}\n"
