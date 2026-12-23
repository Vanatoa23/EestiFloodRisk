"""Station stage. Shown beside the evidence and never combined with terrain."""

import math
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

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


def distance_m(x: float, y: float, station_x: float, station_y: float) -> float:
    return math.hypot(x - station_x, y - station_y)
