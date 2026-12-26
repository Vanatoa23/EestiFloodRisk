import argparse
import sys
from decimal import Decimal
from pathlib import Path
from typing import NoReturn

from eestifloodrisk import __version__, occurrence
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


def usage_error(_message: str) -> NoReturn:
    """For water-history: one fixed line, because the usual message repeats the input."""
    sys.exit(occurrence.refuse("USAGE"))


def main(argv: list[str] | None = None) -> int:
    """Exit code 0: a result was given, including "insufficient evidence". 2: no result."""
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
    history = commands.add_parser(
        "water-history",
        allow_abbrev=False,
        help="show how often satellites recorded water around a location",
        description="Report what JRC Global Surface Water v1.5 occurrence, March 1984 to December "
        "2024, records in the cells around a location. It reads one local file and is historical "
        "observed water only, not a hazard map.",
    )
    history.add_argument(
        "--lon", required=True, help="WGS 84 longitude in decimal degrees, from 21.5 to below 28.3"
    )
    history.add_argument(
        "--lat", required=True, help="WGS 84 latitude in decimal degrees, from above 57.4 to 59.9"
    )
    history.add_argument(
        "--manifest", required=True, metavar="FILE", help="JSON file that describes the local tile"
    )
    history.add_argument("--format", choices=("text", "json"), default="text")
    arguments = sys.argv[1:] if argv is None else argv
    # The main parser takes no option with a value, so the first other word is the subcommand.
    if next((a for a in arguments if not a.startswith("-")), None) == "water-history":
        parser.error = history.error = usage_error  # the main parser reports unknown arguments
    options = parser.parse_args(arguments)
    if hasattr(sys.stdout, "reconfigure"):  # show what a console cannot display as an escape
        sys.stdout.reconfigure(errors="backslashreplace")
    if options.command == "water-history":
        return occurrence.command(options.lon, options.lat, options.manifest, options.format)
    try:
        if options.command == "locate":
            print(locate(options.lon, options.lat), end="")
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
