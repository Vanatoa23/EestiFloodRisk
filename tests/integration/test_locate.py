"""The coordinate command as a user runs it."""

import subprocess
import sys

import pytest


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
