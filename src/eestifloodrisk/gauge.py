"""Station stage. Shown beside the evidence and never combined with terrain."""

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, localcontext

from eestifloodrisk.errors import InputError


@dataclass(frozen=True)
class Stage:
    day: date
    stage_cm: Decimal
    meaning: str
    zero_m: Decimal
    zero_reference: str
    zero_verified_for_day: bool

    def absolute_height_m(self) -> Decimal:
        if not self.zero_verified_for_day:
            raise InputError(
                "The station zero is not verified for this date, "
                "so stage cannot be converted to an absolute height."
            )
        return self.zero_m + self.stage_cm / 100


def distance_m(x: Decimal, y: Decimal, station_x: Decimal, station_y: Decimal) -> Decimal:
    """Distance to the nearest 0.1 m. Enough digits are carried to round only once."""
    with localcontext(prec=100):
        distance = ((x - station_x) ** 2 + (y - station_y) ** 2).sqrt()
        return distance.quantize(Decimal("0.1"), ROUND_HALF_UP)
