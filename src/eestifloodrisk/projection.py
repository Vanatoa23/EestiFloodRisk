"""Convert one place between WGS 84 and Estonian national coordinates (EPSG:3301, L-EST97).

Definition: Estonian regulation "Geodeetiline süsteem", section 6 (RT I, 28.12.2024, 53).
The regulation calls northing x and easting y; here they are always named in full.

Section 4(5) counts ETRS89 and WGS 84 coordinates in Estonia as identical. This hides a real
difference of up to about a metre: the calculation is exact to well under a millimetre, but the
position is not.
"""

import math
from decimal import Decimal
from typing import NamedTuple

from eestifloodrisk.decimals import plain
from eestifloodrisk.errors import InputError

Number = int | float | Decimal
Limits = dict[str, tuple[int, int]]

# A box around Estonia with its sea and strips of its neighbours. Limits are included.
GEOGRAPHIC_LIMITS: Limits = {"longitude": (20, 29), "latitude": (57, 60)}
# Slightly larger than that box: only rejects what is clearly not a position.
PROJECTED_LIMITS: Limits = {"easting": (250_000, 810_000), "northing": (6_300_000, 6_670_000)}
ROUNDING_SLACK = 1e-9  # degrees, for a calculated place only

SEMI_MAJOR_AXIS = 6_378_137.0  # GRS80, metres
FLATTENING = 1 / 298.257222101  # GRS80
ECCENTRICITY = math.sqrt(FLATTENING * (2 - FLATTENING))
PARALLEL_SOUTH = math.radians(58)
PARALLEL_NORTH = math.radians(59 + 20 / 60)
ORIGIN_LATITUDE = math.radians(57 + 31 / 60 + 3.19415 / 3600)
CENTRAL_MERIDIAN = 24  # degrees
ORIGIN_EASTING = 500_000
ORIGIN_NORTHING = 6_375_000

TOLERANCE = 1e-14  # radians
MAX_ROUNDS = 30  # each round gains about two digits, so fewer than ten are needed


class Projected(NamedTuple):
    """Metres in EPSG:3301."""

    easting: float
    northing: float


class Geographic(NamedTuple):
    """Decimal degrees in WGS 84."""

    longitude: float
    latitude: float


def _parallel_radius(latitude: float) -> float:
    """Radius of the circle of latitude, as a share of the semi-major axis."""
    sine = math.sin(latitude)
    return math.cos(latitude) / math.sqrt(1 - (ECCENTRICITY * sine) ** 2)


def _flattening_factor(latitude: float) -> float:
    """What the ellipsoid changes compared with a sphere."""
    part = ECCENTRICITY * math.sin(latitude)
    return ((1 - part) / (1 + part)) ** (ECCENTRICITY / 2)


def _conformal(latitude: float) -> float:
    """Tangent of half the conformal distance from the pole."""
    return math.tan(math.pi / 4 - latitude / 2) / _flattening_factor(latitude)


CONE = math.log(_parallel_radius(PARALLEL_SOUTH) / _parallel_radius(PARALLEL_NORTH)) / math.log(
    _conformal(PARALLEL_SOUTH) / _conformal(PARALLEL_NORTH)
)
SCALE = (
    SEMI_MAJOR_AXIS * _parallel_radius(PARALLEL_SOUTH) / (CONE * _conformal(PARALLEL_SOUTH) ** CONE)
)
ORIGIN_RADIUS = SCALE * _conformal(ORIGIN_LATITUDE) ** CONE


def _require_finite(name: str, value: Number) -> None:
    known = isinstance(value, int | float | Decimal) and not isinstance(value, bool)
    try:
        # math.isfinite fails on a signalling NaN, so Decimal uses its own test.
        test = value.is_finite if isinstance(value, Decimal) else lambda: math.isfinite(value)
        finite = known and test()
    except OverflowError:  # a whole number too large for a float
        finite = False
    if not finite:
        raise InputError(f"The {name} must be a finite number of a plausible size.")


def _within(first: Number, second: Number, limits: Limits, slack: float = 0) -> bool:
    return all(
        low - slack <= value <= high + slack
        for value, (low, high) in zip((first, second), limits.values(), strict=True)
    )


def _shown(value: Number) -> str:
    """The value as given, but never thousands of digits."""
    exact = Decimal(str(value))
    text = plain(value) if -40 < exact.adjusted() < 40 else str(exact)
    return text if len(text) <= 60 else f"{text[:60]}..."


def _pair(first: Number, second: Number, limits: Limits) -> str:
    first_name, second_name = limits
    return f"{first_name} {_shown(first)}, {second_name} {_shown(second)}"


def _ranges(limits: Limits) -> str:
    return " and ".join(f"{name} {low} to {high}" for name, (low, high) in limits.items())


def _require_accepted(first: Number, second: Number, limits: Limits) -> None:
    """Compare the exact values, before any conversion to float could round them."""
    first_name, second_name = limits
    _require_finite(first_name, first)
    _require_finite(second_name, second)
    if _within(first, second, limits):
        return
    given = _pair(first, second, limits)
    if _within(second, first, limits):
        raise InputError(
            f"The two values look swapped: {given}. Give {first_name} first, then {second_name}."
        )
    raise InputError(f"The place ({given}) is outside the accepted area: {_ranges(limits)}.")


def to_projected(longitude: Number, latitude: Number) -> Projected:
    """WGS 84 decimal degrees to EPSG:3301 metres."""
    _require_accepted(longitude, latitude, GEOGRAPHIC_LIMITS)
    radius = SCALE * _conformal(math.radians(float(latitude))) ** CONE
    angle = CONE * math.radians(float(longitude) - CENTRAL_MERIDIAN)
    return Projected(
        easting=ORIGIN_EASTING + radius * math.sin(angle),
        northing=ORIGIN_NORTHING + ORIGIN_RADIUS - radius * math.cos(angle),
    )


def _latitude(conformal: float) -> float:
    """Inverse of _conformal. There is no closed formula, so repeat until it stops changing."""
    latitude = math.pi / 2 - 2 * math.atan(conformal)
    for _ in range(MAX_ROUNDS):
        previous = latitude
        latitude = math.pi / 2 - 2 * math.atan(conformal * _flattening_factor(previous))
        if abs(latitude - previous) < TOLERANCE:
            return latitude
    raise ArithmeticError("The latitude calculation did not converge.")


def to_geographic(easting: Number, northing: Number) -> Geographic:
    """EPSG:3301 metres to WGS 84 decimal degrees."""
    _require_accepted(easting, northing, PROJECTED_LIMITS)
    east = float(easting) - ORIGIN_EASTING
    south = ORIGIN_RADIUS - (float(northing) - ORIGIN_NORTHING)  # from the tip of the cone
    conformal = (math.hypot(east, south) / SCALE) ** (1 / CONE)
    place = Geographic(
        longitude=CENTRAL_MERIDIAN + math.degrees(math.atan2(east, south) / CONE),
        latitude=math.degrees(_latitude(conformal)),
    )
    if not _within(*place, GEOGRAPHIC_LIMITS, ROUNDING_SLACK):
        raise InputError(
            f"The place ({_pair(easting, northing, PROJECTED_LIMITS)}) is at "
            f"{_pair(*place, GEOGRAPHIC_LIMITS)}. This is outside the accepted area: "
            f"{_ranges(GEOGRAPHIC_LIMITS)}."
        )
    return place
