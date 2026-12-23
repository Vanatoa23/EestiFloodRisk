import argparse
import json
import sys
from pathlib import Path

from eestifloodrisk import __version__
from eestifloodrisk.decimals import parse_decimal
from eestifloodrisk.errors import InputError
from eestifloodrisk.report import build, render
from eestifloodrisk.scenario import load


def coordinate(text: str):
    try:
        return parse_decimal(text)
    except InputError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def main(argv: list[str] | None = None) -> int:
    """Exit code 0: a result was given, including "insufficient evidence". 2: invalid input."""
    parser = argparse.ArgumentParser(
        prog="eestifloodrisk",
        description="Compare surface-water evidence at one location on two dates. "
        "This version uses invented data only.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("demo", help="run the synthetic demonstration")
    demo.add_argument("--x", type=coordinate, default="15", help="metres east (default: 15)")
    demo.add_argument("--y", type=coordinate, default="25", help="metres north (default: 25)")
    demo.add_argument("--format", choices=("text", "json"), default="text")
    demo.add_argument("--scenario", type=Path, help="another synthetic scenario file")
    options = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):  # show what a console cannot display as an escape
        sys.stdout.reconfigure(errors="backslashreplace")
    try:
        result = build(load(options.scenario), options.x, options.y)
    except InputError as error:
        print(f"Cannot give a result. {error}", file=sys.stderr)
        return 2
    if options.format == "json":
        print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    else:
        print(render(result), end="")
    return 0
