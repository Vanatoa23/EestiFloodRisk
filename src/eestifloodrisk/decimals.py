"""Read numbers exactly as written, so rounding cannot move a point or a polygon vertex."""

from decimal import Decimal, InvalidOperation

from eestifloodrisk.errors import InputError

MAX_NUMBER = 10**9  # far beyond any valid coordinate, height or digital number
MAX_DECIMALS = 30


def parse_decimal(text: str) -> Decimal:
    try:
        value = Decimal(text)
    except InvalidOperation as error:
        raise InputError(f"'{text[:40]}' is not a number.") from error
    if not value.is_finite() or not -MAX_NUMBER <= value <= MAX_NUMBER:
        raise InputError(f"'{text[:40]}' is not a finite number of a plausible size.")
    if value.as_tuple().exponent < -MAX_DECIMALS:
        raise InputError(f"'{text[:40]}' has more than {MAX_DECIMALS} decimals.")
    return value
