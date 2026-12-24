"""Read numbers exactly as written, so rounding cannot move a point or a polygon vertex."""

import re
from decimal import Decimal

from eestifloodrisk.errors import InputError

MAX_NUMBER = 10**9  # far beyond any valid coordinate, height or digital number
MAX_DECIMALS = 30
NUMBER = re.compile(r"[+-]?[0-9]+(\.[0-9]+)?([eE][+-]?[0-9]{1,4})?")


def parse_decimal(text: str) -> Decimal:
    shown = ascii(text[:40])
    if not NUMBER.fullmatch(text):
        raise InputError(f"{shown} is not a number of a plausible size, such as 15 or 15.5.")
    value = Decimal(text)
    if not -MAX_NUMBER <= value <= MAX_NUMBER or value.as_tuple().exponent > 9:
        raise InputError(f"{shown} is not a number of a plausible size.")
    if value.as_tuple().exponent < -MAX_DECIMALS:
        raise InputError(f"{shown} has more than {MAX_DECIMALS} decimals.")
    return value


def plain(value: int | float | Decimal) -> str:
    """Every digit, never scientific notation, without a trailing ".0"."""
    text = f"{Decimal(str(value)):f}"
    return text.rstrip("0").rstrip(".") if "." in text else text
