import argparse
import re
import sys
from decimal import Decimal
from pathlib import Path

from eestifloodrisk import __version__, hazard
from eestifloodrisk.decimals import parse_decimal, plain
from eestifloodrisk.errors import InputError
from eestifloodrisk.pilot import pilot_coverage
from eestifloodrisk.projection import to_projected
from eestifloodrisk.report import build, render, to_json
from eestifloodrisk.scenario import load


def coordinate(text: str):
    try:
        return parse_decimal(text)
    except InputError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def megabytes(text: str) -> int:
    if not re.fullmatch(r"[1-9]|1[0-9]|20", text):
        raise argparse.ArgumentTypeError(f"{text[:40]!a} is not a whole number from 1 to 20.")
    return int(text)


def locate(longitude: Decimal, latitude: Decimal) -> str:
    """The place in both coordinate systems, and what can be said about flooding there."""
    try:
        place = to_projected(longitude, latitude)
    except ArithmeticError as error:
        raise InputError("The program could not convert this position.") from error
    inside, near_edge = pilot_coverage(place.easting, place.northing)
    if inside:
        coverage = (
            "Coverage: inside the pilot area\n"
            "Flood answer: insufficient evidence\n"
            "Reason: no accepted gauge record\n"
            "Reason: no accepted historical flood outline\n"
        )
    else:
        coverage = "Coverage: outside the pilot area\n"
    if near_edge:
        coverage += (
            "Warning: within 2 m of the pilot edge; position uncertainty could change this answer\n"
        )
    return (
        f"longitude {plain(longitude)}, latitude {plain(latitude)} (WGS 84, decimal degrees)\n"
        f"easting {place.easting:.2f} m, northing {place.northing:.2f} m (EPSG:3301, L-EST97)\n"
        "WGS 84 and the Estonian system are treated as identical, "
        "which can shift the position by about a metre.\n"
        "This only converts coordinates. It says nothing about water or flooding.\n"
        f"{coverage}"
        "Position accuracy: about 1 m at best\n"
    )


def main(argv: list[str] | None = None, *, fetch: hazard.Fetch | None = None) -> int:
    """Exit code 0: a result was given, including "insufficient evidence". 2: no result.

    `fetch` replaces the network access of the hazard command. It does not open its live gate.
    """
    parser = argparse.ArgumentParser(
        prog="eestifloodrisk",
        description="Compare surface-water evidence at one location on two dates, "
        "or convert one location to Estonian national coordinates.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser(
        "demo",
        help="run the synthetic demonstration",
        description="Compare surface-water evidence at one location on two dates. "
        "This command uses invented data only.",
    )
    demo.add_argument("--x", type=coordinate, default="15", help="metres east (default: 15)")
    demo.add_argument("--y", type=coordinate, default="25", help="metres north (default: 25)")
    demo.add_argument("--format", choices=("text", "json"), default="text")
    demo.add_argument("--scenario", type=Path, help="another synthetic scenario file")
    place = commands.add_parser(
        "locate",
        help="convert a location to Estonian national coordinates",
        description="Convert WGS 84 longitude and latitude to Estonian national coordinates "
        "(EPSG:3301). This says nothing about water or flooding.",
    )
    place.add_argument(
        "--lon", type=coordinate, required=True, help="longitude in decimal degrees, 20 to 29"
    )
    place.add_argument(
        "--lat", type=coordinate, required=True, help="latitude in decimal degrees, 57 to 60"
    )
    maps = commands.add_parser(
        "hazard",
        help="look up the official flood-hazard maps at a location (switched off)",
        description="Look up what the official Estonian flood-hazard maps say at one place. "
        "Live use is switched off until the project owner approves it.",
        allow_abbrev=False,  # permission to send must be written out in full
    )
    maps.add_argument(
        "--easting", type=coordinate, required=True, help="EPSG:3301 easting in metres"
    )
    maps.add_argument(
        "--northing", type=coordinate, required=True, help="EPSG:3301 northing in metres"
    )
    maps.add_argument(
        "--live",
        action="store_true",
        help="allow sending the approximate location (a 300 m box) to teenus.maaamet.ee",
    )
    maps.add_argument("--format", choices=("text", "json"), default="text")
    maps.add_argument(
        "--max-mb",
        type=megabytes,
        default=20,
        metavar="1..20",
        help="most data to download, in units of 1,000,000 bytes (default: 20)",
    )
    options = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):  # show what a console cannot display as an escape
        sys.stdout.reconfigure(errors="backslashreplace")
    try:
        if options.command == "locate":
            print(locate(options.lon, options.lat), end="")
            return 0
        if options.command == "hazard":
            hazard.check_command(options.easting, options.northing, options.live)
            answer = hazard.look_up(
                options.easting,
                options.northing,
                fetch=hazard.fetch_https if fetch is None else fetch,
                max_total_bytes=options.max_mb * 1_000_000,
            )
            if options.format == "json":
                print(to_json(answer))
            else:
                print(hazard.render_hazard(answer), end="")
            if not hazard.has_answer(answer):
                raise InputError("The source gave no usable answer for any layer.")
            return 0
        result = build(load(options.scenario), options.x, options.y)
    except InputError as error:
        print(f"Cannot give a result. {error}", file=sys.stderr)
        return 2
    if options.format == "json":
        print(to_json(result))
    else:
        print(render(result), end="")
    return 0
