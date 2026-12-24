"""Load and validate one self-contained scenario file."""

import hashlib
import json
import math
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from importlib.resources import files
from pathlib import Path

import numpy as np

from eestifloodrisk.decimals import MAX_NUMBER, parse_decimal, plain
from eestifloodrisk.errors import InputError
from eestifloodrisk.exposure import Point, parse_polygon
from eestifloodrisk.gauge import Stage
from eestifloodrisk.grid import Grid
from eestifloodrisk.manifest import check_manifest
from eestifloodrisk.water import Observation, Pair

SYNTHETIC_CRS = "LOCAL-SYNTHETIC"
SYNTHETIC_HEIGHT = "LOCAL-SYNTHETIC-HEIGHT"
CELL_M = 10
MIN_TERRAIN_COVERAGE_PCT = 99
# Conventions this version can honour. The optical one is checked against each date.
MISSING_VALUES = {
    "terrain": "null",
    "gauge": "no missing values",
    "building": "no missing values",
}
MIN_HEIGHT_M, MAX_HEIGHT_M = -500, 9000
MIN_STAGE_CM, MAX_STAGE_CM = -500, 5000
MAX_NESTING = 20
UNITS = {"optical": "DN", "gauge": "cm", "terrain": "m", "building": "m"}


@dataclass(frozen=True)
class Scenario:
    title: str
    sha256: str
    grid: Grid
    pair: Pair
    times: dict[str, datetime]
    stages: dict[str, Stage]
    station_name: str
    station_xy: tuple[Decimal, Decimal]
    terrain: np.ndarray
    terrain_qualifies: bool
    building: list[Point]
    manifests: dict[str, dict]


def _in_range(value: int | Decimal) -> bool:
    return -MAX_NUMBER <= value <= MAX_NUMBER


def _get(container, key: str, kind, where: str):
    value = container.get(key) if isinstance(container, dict) else None
    kinds = kind if isinstance(kind, tuple) else (kind,)
    if type(value) not in kinds:
        raise InputError(f"'{where}.{key}' is missing or has the wrong type.")
    if type(value) in (int, Decimal) and not _in_range(value):
        raise InputError(f"'{where}.{key}' must be a finite number of a plausible size.")
    if type(value) is str and not value.strip():
        raise InputError(f"'{where}.{key}' must not be empty.")
    return value


def _array(container, key: str, where: str, shape, kinds) -> np.ndarray:
    rows = _get(container, key, list, where)
    if len(rows) != shape[0] or any(not isinstance(r, list) or len(r) != shape[1] for r in rows):
        raise InputError(f"'{where}.{key}' must have {shape[0]} rows of {shape[1]} values.")
    if any(type(value) not in kinds for row in rows for value in row):
        raise InputError(f"'{where}.{key}' contains a value of the wrong type.")
    if any(value is not None and not _in_range(value) for row in rows for value in row):
        raise InputError(f"'{where}.{key}' contains a number of an implausible size.")
    return np.array(
        [[math.nan if value is None else value for value in row] for row in rows],
        dtype=np.int64 if kinds == (int,) else np.float64,
    )


def _time(container, key: str, where: str) -> datetime:
    text = _get(container, key, str, where)
    try:
        value = datetime.fromisoformat(text)
    except ValueError as error:
        raise InputError(f"'{where}.{key}' is not an ISO 8601 time.") from error
    if value.isoformat() != text:
        raise InputError(f"'{where}.{key}' must be written like 2001-05-05T09:40:00+00:00.")
    if value.utcoffset() is None:
        raise InputError(f"'{where}.{key}' needs an explicit UTC offset.")
    if not 1970 <= value.year <= 2100:
        raise InputError(f"'{where}.{key}' must be between the years 1970 and 2100.")
    return value


def _stage(gauge, name: str, observed: datetime) -> Stage:
    where = f"gauge.{name}"
    record = _get(gauge, name, dict, "gauge")
    try:
        day = date.fromisoformat(_get(record, "date", str, where))
    except ValueError as error:
        raise InputError(f"'{where}.date' is not an ISO 8601 date.") from error
    if day.isoformat() != record["date"]:
        raise InputError(f"'{where}.date' must be written like 2001-05-05.")
    offset = _get(gauge, "day_utc_offset_hours", int, "gauge")
    if not -12 <= offset <= 14:
        raise InputError("'gauge.day_utc_offset_hours' must be between -12 and 14.")
    if observed.astimezone(timezone(timedelta(hours=offset))).date() != day:
        raise InputError(f"'{where}.date' is not the day of the satellite observation.")
    return Stage(
        day=day,
        stage_cm=Decimal(_get(record, "stage_cm", (int, Decimal), where)),
        meaning=_get(gauge, "meaning", str, "gauge"),
        zero_m=Decimal(_get(gauge, "zero_m", (int, Decimal), "gauge")),
        zero_reference=_get(gauge, "zero_reference", str, "gauge"),
        zero_verified_for_day=_get(record, "zero_verified", bool, where),
    )


def _check_text(value, depth: int = 0) -> None:
    """Refuse control characters and broken Unicode, which could corrupt the report."""
    if depth > MAX_NESTING:
        raise InputError("Scenario is nested too deeply.")
    if isinstance(value, str):
        if not value.isprintable():
            raise InputError("Scenario contains text with unprintable characters.")
    elif isinstance(value, dict):
        for key, item in value.items():
            _check_text(key)
            _check_text(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            _check_text(item, depth + 1)


def _check_measurement(value: int | Decimal, low: int, high: int, what: str) -> None:
    if Decimal(value).as_tuple().exponent < -3:
        raise InputError(f"{what} must not have more than 3 decimals.")
    if not low <= value <= high:
        raise InputError(f"{what} must be between {low} and {high}.")


def _observation(record, where: str, shape) -> Observation:
    baseline = _get(record, "processing_baseline", str, where)
    if not re.fullmatch(r"[0-9]{2}\.[0-9]{2}", baseline):
        raise InputError(f"'{where}.processing_baseline' must look like 04.00.")
    names = ("green_offset", "nir_offset")
    if baseline < "04.00":  # the offset fields did not exist yet
        if any(name in record for name in names):
            raise InputError(f"'{where}' has offset fields, but baselines before 04.00 have none.")
        offsets = dict.fromkeys(names, 0)
    else:
        offsets = {name: _get(record, name, int, where) for name in names}
    return Observation.from_digital_numbers(
        green_dn=_array(record, "green_dn", where, shape, (int,)),
        nir_dn=_array(record, "nir_dn", where, shape, (int,)),
        green_flagged=_array(record, "green_flagged", where, shape, (int,)),
        nir_flagged=_array(record, "nir_flagged", where, shape, (int,)),
        scl=_array(record, "scl", where, shape, (int,)),
        quantification=_get(record, "quantification", (int, Decimal), where),
        nodata_dn=_get(record, "nodata_dn", int, where),
        saturated_dn=_get(record, "saturated_dn", int, where),
        **offsets,
    )


def _reject_constant(name: str):
    raise InputError(f"Scenario contains {name}, which is not a valid number.")


def _unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise InputError("Scenario contains a repeated field name.")
    return result


def load(path: Path | None = None) -> Scenario:
    """Load a scenario file, or the built-in synthetic one when no path is given."""
    source = path or files("eestifloodrisk") / "fixtures" / "synthetic_v1.json"
    try:
        raw = source.read_bytes()
    except OSError as error:
        raise InputError(f"Cannot read scenario file: {error.strerror}.") from error
    try:
        root = json.loads(
            raw,
            parse_float=parse_decimal,
            parse_constant=_reject_constant,
            object_pairs_hook=_unique_keys,
        )
    except InputError:
        raise
    except (ValueError, RecursionError) as error:
        raise InputError("Scenario file is not valid JSON.") from error
    _check_text(root)
    return _build(root, hashlib.sha256(raw).hexdigest())


def _build(root, digest: str) -> Scenario:
    title = _get(root, "title", str, "scenario")
    spec = _get(root, "grid", dict, "scenario")
    number = (int, Decimal)
    grid = Grid(
        crs=_get(spec, "crs", str, "grid"),
        # Whole metres keep every cell edge exact.
        xmin=_get(spec, "xmin", int, "grid"),
        ymax=_get(spec, "ymax", int, "grid"),
        cell_m=_get(spec, "cell_m", int, "grid"),
        rows=_get(spec, "rows", int, "grid"),
        cols=_get(spec, "cols", int, "grid"),
    )
    if grid.crs != SYNTHETIC_CRS:
        raise InputError(f"Grid CRS must be {SYNTHETIC_CRS} in this version, not {grid.crs}.")

    data, manifests = {}, {}
    for name, units in UNITS.items():
        data[name] = _get(root, name, dict, "scenario")
        manifests[name] = data[name].get("manifest")
        check_manifest(name, manifests[name], grid.crs, units)
    if grid.cell_m != CELL_M:
        raise InputError(f"Grid cells must be {CELL_M} m, not {plain(grid.cell_m)} m.")
    for name in ("optical", "terrain"):
        if manifests[name]["native_resolution"] != f"{CELL_M} m":
            raise InputError(f"Dataset '{name}' does not have the {CELL_M} m grid resolution.")
        bounds = f"x {grid.xmin} to {grid.xmax:.0f}, y {grid.ymin:.0f} to {grid.ymax}"
        if manifests[name]["bounds"] != bounds:
            raise InputError(f"Manifest bounds of '{name}' do not match the grid ({bounds}).")
    for name in ("optical", "building"):
        if isinstance(manifests[name]["vertical_reference"], str):
            raise InputError(f"Dataset '{name}' has no heights, so it has no vertical reference.")
    for name, convention in MISSING_VALUES.items():
        if manifests[name]["missing_value"] != convention:
            raise InputError(f"Manifest missing value of '{name}' must be '{convention}'.")
    for name in ("terrain", "gauge"):
        if manifests[name]["vertical_reference"] != SYNTHETIC_HEIGHT:
            raise InputError(f"The {name} vertical reference is not the synthetic height system.")

    observations, times = {}, {}
    for name in ("reference", "event"):
        where = f"optical.{name}"
        record = _get(data["optical"], name, dict, "optical")
        times[name] = _time(record, "acquired_at", where)
        observations[name] = _observation(record, where, grid.shape)
        declared = f"digital number {record['nodata_dn']}"
        if manifests["optical"]["missing_value"] != declared:
            raise InputError(f"'{where}.nodata_dn' does not match the manifest missing value.")

    terrain = _array(data["terrain"], "height_m", "terrain", grid.shape, (int, Decimal, type(None)))
    for height in (h for row in data["terrain"]["height_m"] for h in row if h is not None):
        _check_measurement(height, MIN_HEIGHT_M, MAX_HEIGHT_M, "Terrain heights in metres")
    gauge = data["gauge"]
    stages = {name: _stage(gauge, name, times[name]) for name in times}
    if stages["reference"].day == stages["event"].day:
        raise InputError("Reference and event observations must be on different days.")
    declared_times = {
        "optical": " and ".join(times[name].isoformat() for name in ("reference", "event")),
        "gauge": " and ".join(stages[name].day.isoformat() for name in ("reference", "event")),
    }
    for name, declared in declared_times.items():
        if manifests[name]["observed_at"] != declared:
            raise InputError(f"Manifest observation times of '{name}' do not match its data.")
    for stage in stages.values():
        _check_measurement(
            stage.stage_cm, MIN_STAGE_CM, MAX_STAGE_CM, "Station stage in centimetres"
        )
        _check_measurement(stage.zero_m, MIN_HEIGHT_M, MAX_HEIGHT_M, "Station zero in metres")
    if stages["event"].zero_reference != SYNTHETIC_HEIGHT:
        raise InputError("Station zero reference is not the synthetic height system.")
    return Scenario(
        title=title,
        sha256=digest,
        grid=grid,
        pair=Pair.build(observations["reference"], observations["event"]),
        times=times,
        stages=stages,
        station_name=_get(gauge, "station", str, "gauge"),
        station_xy=(
            Decimal(_get(gauge, "x", number, "gauge")),
            Decimal(_get(gauge, "y", number, "gauge")),
        ),
        terrain=terrain,
        terrain_qualifies=bool(
            np.isfinite(terrain).sum() * 100 >= MIN_TERRAIN_COVERAGE_PCT * terrain.size
        ),
        building=parse_polygon(_get(data["building"], "polygon", list, "building")),
        manifests=manifests,
    )
