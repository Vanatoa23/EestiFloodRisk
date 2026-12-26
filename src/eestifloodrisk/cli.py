import argparse
import os
import sys
from decimal import Decimal
from pathlib import Path

from eestifloodrisk import __version__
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


def refuse(code: str) -> int:
    """Say why a portfolio command gave no result, in one fixed line."""
    from eestifloodrisk.portfolio import MESSAGES

    try:
        sys.stderr.write(f"Cannot give a result. [{code}] {MESSAGES[code]}\n")
        sys.stderr.flush()
    except (OSError, ValueError, AttributeError):
        silence(sys.stderr)
    return 2


def silence(stream) -> None:
    """Send what a broken stream still holds nowhere. Python would complain about it at the end."""
    try:
        nowhere = os.open(os.devnull, os.O_WRONLY)
        os.dup2(nowhere, stream.fileno())
        os.close(nowhere)
    except (OSError, ValueError, AttributeError):
        pass


def write_result(text: str) -> None:
    try:
        sys.stdout.write(text)
        sys.stdout.flush()
    except (OSError, ValueError, AttributeError):
        silence(sys.stdout)
        raise


class Parser(argparse.ArgumentParser):
    private = False  # True: a wrong command line gets the fixed line, not a copy of its arguments

    def error(self, message):
        if self.private:
            sys.exit(refuse("USAGE"))
        super().error(message)


def add_portfolio_commands(commands) -> None:
    """These may hold private names, so nothing from the command line is ever printed."""
    example = commands.add_parser(
        "portfolio-example",
        help="write an invented portfolio to try the next command",
        description="Write portfolio.xlsx, map.json and provider.json to a new folder. "
        "Everything in them is invented.",
        allow_abbrev=False,
    )
    example.add_argument("--out-dir", required=True, metavar="DIR", help="a folder to create")
    portfolio = commands.add_parser(
        "portfolio",
        help="add synthetic flood columns to a copy of an Excel portfolio",
        description="Copy an Excel portfolio with flood columns added, and write a separate "
        "report. Every number comes from an invented provider file, never from real flood data.",
        allow_abbrev=False,
    )
    example.private = portfolio.private = True
    for name, metavar, text in (
        ("--input", "IN.xlsx", "the portfolio; it is not changed"),
        ("--sheet", "NAME", "the worksheet with the portfolio"),
        ("--map", "MAP.json", "which column holds what"),
        ("--provider", "SYNTH.json", "invented numbers for areas and buildings"),
        ("--out", "OUT.xlsx", "the new workbook; must not exist"),
        ("--report", "REPORT.xlsx", "the new report; must not exist"),
    ):
        portfolio.add_argument(name, required=True, metavar=metavar, help=text)


def run_portfolio(options) -> int:
    from eestifloodrisk import portfolio, portfolio_example

    command = portfolio if options.command == "portfolio" else portfolio_example
    try:
        portfolio.quietly(command.run, options, write_result)
    except portfolio.RefusalError as refusal:
        return refuse(refusal.code)
    except (Exception, KeyboardInterrupt):  # the reason could name a path or a cell
        return refuse("INTERNAL")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Exit code 0: a result was given, including "insufficient evidence". 2: no result."""
    parser = Parser(
        prog="eestifloodrisk",
        description="Compare surface-water evidence at one location on two dates, "
        "convert one location to Estonian national coordinates, "
        "or add synthetic flood columns to an Excel portfolio.",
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
    add_portfolio_commands(commands)
    options, unknown = parser.parse_known_args(argv)
    if unknown:
        if options.command.startswith("portfolio"):
            return refuse("USAGE")
        parser.error(f"unrecognized arguments: {' '.join(unknown)}")
    if hasattr(sys.stdout, "reconfigure"):  # show what a console cannot display as an escape
        sys.stdout.reconfigure(errors="backslashreplace")
    if options.command.startswith("portfolio"):
        return run_portfolio(options)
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
