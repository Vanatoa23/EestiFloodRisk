import argparse
import json
import sys
from pathlib import Path

from eestifloodrisk import __version__
from eestifloodrisk.decimals import parse_decimal
from eestifloodrisk.errors import InputError
from eestifloodrisk.report import build, render, to_json
from eestifloodrisk.scenario import load
from eestifloodrisk.stage import normalise
from eestifloodrisk.stage import render as render_stage
from eestifloodrisk.stage_source import SERIES, fetch, load_record, parse_day


def coordinate(text: str):
    try:
        return parse_decimal(text)
    except InputError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def _refuse(message) -> int:
    """One line on stderr, whatever a file name or argument contains."""
    line = "".join(c if c.isprintable() else ascii(c)[1:-1] for c in str(message))
    print(f"Cannot give a result. {line}", file=sys.stderr)
    return 2


def _stage(options: argparse.Namespace) -> int:
    try:
        if options.stage_command == "fetch":
            record = fetch(
                options.series, parse_day(options.first), parse_day(options.last), options.save
            )
            result = normalise(record)
            counts = result["counts"]
            present = counts["expected"] - counts["missing"]
            print(f"Saved {present} of {counts['expected']} {record.series} readings.")
        else:
            result = normalise(load_record(options.file))
            if options.format == "json":
                print(json.dumps(result, indent=2))  # ASCII, so valid in any console encoding
            else:
                print(render_stage(result), end="")
    except InputError as error:
        return _refuse(error)
    return 0


def main(argv: list[str] | None = None) -> int:
    """Exit code 0: a result was given, including "insufficient evidence". 2: invalid input."""
    parser = argparse.ArgumentParser(
        prog="eestifloodrisk",
        description="Surface-water evidence at one location (invented data) and official river "
        "gauge readings (Tartu, 2023 and 2024).",
    )
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("demo", help="run the synthetic demonstration")
    demo.add_argument("--x", type=coordinate, default="15", help="metres east (default: 15)")
    demo.add_argument("--y", type=coordinate, default="25", help="metres north (default: 25)")
    demo.add_argument("--format", choices=("text", "json"), default="text")
    demo.add_argument("--scenario", type=Path, help="another synthetic scenario file")
    stage = commands.add_parser("stage", help="official Tartu stage readings")
    stage_commands = stage.add_subparsers(dest="stage_command", required=True)
    stage_fetch = stage_commands.add_parser("fetch", help="download a series and save it")
    stage_fetch.add_argument("series", choices=SERIES)
    stage_fetch.add_argument("--first", required=True, help="first day, YYYY-MM-DD")
    stage_fetch.add_argument("--last", required=True, help="last day, YYYY-MM-DD")
    stage_fetch.add_argument("--save", required=True, type=Path, help="new file to write")
    stage_show = stage_commands.add_parser("show", help="show a saved file")
    stage_show.add_argument("file", type=Path)
    stage_show.add_argument("--format", choices=("text", "json"), default="text")
    for stage_parser in (stage, stage_fetch, stage_show):
        stage_parser.error = lambda message: sys.exit(_refuse(message))
    options, unknown = parser.parse_known_args(argv)
    if unknown:
        problem = stage.error if options.command == "stage" else parser.error
        problem(f"unrecognized arguments: {' '.join(unknown)}")
    if hasattr(sys.stdout, "reconfigure"):  # show what a console cannot display as an escape
        sys.stdout.reconfigure(errors="backslashreplace")
    if options.command == "stage":
        return _stage(options)
    try:
        result = build(load(options.scenario), options.x, options.y)
    except InputError as error:
        return _refuse(error)
    if options.format == "json":
        print(to_json(result))
    else:
        print(render(result), end="")
    return 0
