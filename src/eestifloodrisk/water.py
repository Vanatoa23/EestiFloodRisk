"""Water rule B0, date comparison and eligibility gates (docs/scientific-method.md)."""

import math
from dataclasses import dataclass

import numpy as np

from eestifloodrisk.errors import InputError

NON_WATER, WATER, UNKNOWN = 0, 1, 255
NO_WATER, BOTH, CANDIDATE, NO_LONGER = 0, 1, 2, 3  # comparison codes; UNKNOWN also applies

THRESHOLD = 0.0
SENSITIVITY_THRESHOLDS = (-0.10, 0.10)
MIN_DATE_COVERAGE_PCT = 80
MIN_JOINT_COVERAGE_PCT = 70

SCL_MEANING = {
    0: "no data",
    1: "saturated or defective",
    2: "dark area or cast shadow",
    3: "cloud shadow",
    4: "vegetation",
    5: "not vegetated",
    6: "water",
    7: "unclassified",
    8: "cloud, medium probability",
    9: "cloud, high probability",
    10: "thin cirrus",
    11: "snow or ice",
}
SCL_USABLE = (4, 5, 6)


def ndwi(green: np.ndarray, nir: np.ndarray) -> np.ndarray:
    """(green - nir) / (green + nir), NaN where undefined.

    Both bands must share one scale. The scale cancels, so callers pass offset-corrected
    digital numbers: these are exact integers and leave one rounding step, the division.
    """
    green, nir = np.asarray(green, dtype=np.float64), np.asarray(nir, dtype=np.float64)
    if green.shape != nir.shape:
        raise InputError("Green and near-infrared bands have different shapes.")
    valid = np.isfinite(green) & np.isfinite(nir)
    valid &= np.where(valid, green, -1) >= 0
    valid &= np.where(valid, nir, -1) >= 0
    valid &= np.where(valid, green, 0) + np.where(valid, nir, 0) > 0
    result = np.full(green.shape, np.nan)
    result[valid] = (green[valid] - nir[valid]) / (green[valid] + nir[valid])
    return result


def classify(index: np.ndarray, usable: np.ndarray, threshold: float = THRESHOLD) -> np.ndarray:
    """Water where index > threshold, UNKNOWN where the index or quality is unusable."""
    known = np.isfinite(index) & usable
    result = np.full(index.shape, UNKNOWN, dtype=np.uint8)
    result[known] = np.where(index[known] > threshold, WATER, NON_WATER)
    return result


def compare(reference: np.ndarray, event: np.ndarray) -> np.ndarray:
    if reference.shape != event.shape:
        raise InputError("Reference and event dates have different shapes.")
    result = np.full(event.shape, UNKNOWN, dtype=np.uint8)
    for ref_class, event_class, code in (
        (WATER, WATER, BOTH),
        (NON_WATER, WATER, CANDIDATE),
        (WATER, NON_WATER, NO_LONGER),
        (NON_WATER, NON_WATER, NO_WATER),
    ):
        result[(reference == ref_class) & (event == event_class)] = code
    return result


@dataclass(frozen=True)
class Observation:
    """One classified date."""

    green: np.ndarray  # offset-corrected digital numbers, NaN where missing
    nir: np.ndarray
    saturated: np.ndarray
    band_flagged: np.ndarray  # either band
    scl: np.ndarray
    index: np.ndarray
    water: np.ndarray
    sensitive: np.ndarray  # class differs at a sensitivity threshold

    @classmethod
    def from_digital_numbers(
        cls,
        green_dn,
        nir_dn,
        green_flagged,
        nir_flagged,
        scl,
        green_offset: int,
        nir_offset: int,
        quantification: float,
        nodata_dn: int,
        saturated_dn: int,
    ):
        if not 0 < quantification < math.inf:
            raise InputError("Reflectance quantification value must be positive.")
        layers = (green_dn, nir_dn, green_flagged, nir_flagged, scl)
        if len({layer.shape for layer in layers}) != 1:
            raise InputError("Bands and quality layer have different shapes.")
        if not (0 <= nodata_dn <= 65535 and 0 <= saturated_dn <= 65535):
            raise InputError("Nodata and saturation codes must be within 0 to 65535.")
        if nodata_dn == saturated_dn:
            raise InputError("Nodata and saturation codes must differ.")
        if max(abs(green_offset), abs(nir_offset)) > 65535:
            raise InputError("Reflectance offsets must be within -65535 to 65535.")
        for name, band in (("green", green_dn), ("near-infrared", nir_dn)):
            if band.min() < 0 or band.max() > 65535:
                raise InputError(f"The {name} band has digital numbers outside 0 to 65535.")
        if not all(np.isin(flags, (0, 1)).all() for flags in (green_flagged, nir_flagged)):
            raise InputError("Band quality flags must be 0 (good) or 1 (flagged).")
        band_flagged = (green_flagged == 1) | (nir_flagged == 1)
        undefined = sorted(set(scl.ravel().tolist()) - set(SCL_MEANING))
        if undefined:
            raise InputError(f"Quality layer contains undefined classes: {undefined}.")
        special = (nodata_dn, saturated_dn)
        green = np.where(np.isin(green_dn, special), np.nan, green_dn + float(green_offset))
        nir = np.where(np.isin(nir_dn, special), np.nan, nir_dn + float(nir_offset))
        saturated = (green_dn == saturated_dn) | (nir_dn == saturated_dn)
        index = ndwi(green, nir)
        usable = np.isin(scl, SCL_USABLE) & ~band_flagged
        water = classify(index, usable)
        sensitive = np.zeros(water.shape, dtype=bool)
        for threshold in SENSITIVITY_THRESHOLDS:
            sensitive |= classify(index, usable, threshold) != water
        return cls(green, nir, saturated, band_flagged, scl, index, water, sensitive)

    def unknown_reason(self, row: int, col: int) -> str | None:
        if self.water[row, col] != UNKNOWN:
            return None
        scl = int(self.scl[row, col])
        if scl not in SCL_USABLE:
            return f"quality layer marks this cell as {SCL_MEANING[scl]}"
        if self.band_flagged[row, col]:
            return "a spectral band is flagged as faulty by its own quality mask"
        if self.saturated[row, col]:
            return "a spectral band is saturated here"
        green, nir = self.green[row, col], self.nir[row, col]
        if np.isnan(green) or np.isnan(nir):
            return "a spectral band has no data here"
        if green < 0 or nir < 0:
            return "a spectral band has negative reflectance here"
        return "both spectral bands are zero, so the water index is undefined"


@dataclass(frozen=True)
class Pair:
    """Comparison of two dates with its eligibility gates applied."""

    reference: Observation
    event: Observation
    comparison: np.ndarray  # all UNKNOWN when a gate fails
    known_cells: dict[str, int]
    total_cells: int
    gate_failures: tuple[str, ...]

    @classmethod
    def build(cls, reference: Observation, event: Observation):
        comparison = compare(reference.water, event.water)
        known = {
            "reference": int((reference.water != UNKNOWN).sum()),
            "event": int((event.water != UNKNOWN).sum()),
            "joint": int((comparison != UNKNOWN).sum()),
        }
        total = comparison.size
        failures = tuple(
            f"{label} is classified in {known[key]} of {total} cells; at least {minimum} % needed"
            for key, label, minimum in (
                ("reference", "The reference date", MIN_DATE_COVERAGE_PCT),
                ("event", "The event date", MIN_DATE_COVERAGE_PCT),
                ("joint", "The pair of dates together", MIN_JOINT_COVERAGE_PCT),
            )
            if known[key] * 100 < minimum * total
        )
        if failures:
            comparison = np.full(comparison.shape, UNKNOWN, dtype=np.uint8)
        return cls(reference, event, comparison, known, total, failures)

    def evidence_at(self, row: int, col: int) -> tuple[str, list[str]]:
        """Return the evidence category and the reasons for it."""
        reasons = list(self.gate_failures)
        dates = (("Reference date", self.reference), ("Event date", self.event))
        for label, observation in dates:
            reason = observation.unknown_reason(row, col)
            if reason:
                reasons.append(f"{label}: {reason}")
        if reasons:
            return "insufficient evidence", reasons
        for label, observation in dates:
            if observation.sensitive[row, col]:
                reasons.append(f"{label}: the class changes if the threshold moves by 0.10")
        if reasons:
            return "limited evidence", reasons
        return "usable observation", ["Both dates are classified and stable to the threshold"]
