"""North-up grid. Row 0 is northernmost; a cell owns its west and north edges."""

import math
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from eestifloodrisk.decimals import plain
from eestifloodrisk.errors import InputError

Number = int | float | Decimal


@dataclass(frozen=True)
class Grid:
    crs: str
    xmin: float
    ymax: float
    cell_m: float
    rows: int
    cols: int

    def __post_init__(self):
        if not all(math.isfinite(v) for v in (self.xmin, self.ymax, self.cell_m)):
            raise InputError("Grid origin and cell size must be finite numbers.")
        if self.cell_m <= 0 or self.rows < 1 or self.cols < 1:
            raise InputError("Grid cell size, rows and columns must be positive.")

    @property
    def shape(self) -> tuple[int, int]:
        return self.rows, self.cols

    @property
    def xmax(self) -> float:
        return self.xmin + self.cols * self.cell_m

    @property
    def ymin(self) -> float:
        return self.ymax - self.rows * self.cell_m

    def cell_at(self, x: Number, y: Number) -> tuple[int, int]:
        """Return (row, column) of the cell that owns the point."""
        if not (math.isfinite(x) and math.isfinite(y)):
            raise InputError("Location coordinates must be finite numbers.")
        # Exact arithmetic: rounding could move a point across a cell or grid edge.
        cell = Fraction(self.cell_m)
        row = (Fraction(self.ymax) - Fraction(y)) // cell
        col = (Fraction(x) - Fraction(self.xmin)) // cell
        if not (0 <= row < self.rows and 0 <= col < self.cols):
            raise InputError(
                f"Location x={x}, y={y} is outside the covered area: "
                f"x from {plain(self.xmin)} up to but not including {plain(self.xmax)}, "
                f"y above {plain(self.ymin)} up to {plain(self.ymax)} ({self.crs}, metres)."
            )
        return row, col

    def cell_bounds(self, row: int, col: int) -> tuple[float, float, float, float]:
        """Return (west, south, east, north)."""
        return (
            self.xmin + col * self.cell_m,
            self.ymax - (row + 1) * self.cell_m,
            self.xmin + (col + 1) * self.cell_m,
            self.ymax - row * self.cell_m,
        )
