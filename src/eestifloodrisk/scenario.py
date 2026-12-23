"""Load and validate one self-contained scenario file."""

import hashlib
import json
import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from importlib.resources import files
from pathlib import Path

import numpy as np

from eestifloodrisk.errors import InputError
from eestifloodrisk.exposure import Point, parse_polygon
from eestifloodrisk.gauge import Stage
from eestifloodrisk.grid import Grid
from eestifloodrisk.manifest import check_manifest
from eestifloodrisk.water import Observation, Pair

SYNTHETIC_CRS = "LOCAL-SYNTHETIC"
SYNTHETIC_HEIGHT = "LOCAL-SYNTHETIC-HEIGHT"
MIN_TERRAIN_COVERAGE_PCT = 99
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
    station_xy: tuple[float, float]
    terrain: np.ndarray
    terrain_qualifies: bool
    building: list[Point]
    manifests: dict[str, dict]


def _get(container, key: str, kind, where: str):
    value = container.get(key) if isinstance(container, dict) else None
    kinds = kind if isinstance(kind, tuple) else (kind,)
    if type(value) not in kinds:
        raise InputError(f"'{where}.{key}' is missing or has the wrong type.")
    if type(value) is float and not math.isfinite(value):
        raise InputError(f"'{where}.{key}' must be a finite number.")
    if type(value) is str and not value.strip():
        raise InputError(f"'{where}.{key}' must not be empty.")
    return value


def _array(container, key: str, where: str, shape, kinds) -> np.ndarray:
    rows = _get(container, key, list, where)
    if len(rows) != shape[0] or any(not isinstance(r, list) or len(r) != shape[1] for r in rows):
        raise InputError(f"'{where}.{key}' must have {shape[0]} rows of {shape[1]} values.")
    if any(type(value) not in kinds for row in rows for value in row):
        raise InputError(f"'{where}.{key}' contains a value of the wrong type.")
    try:
        return np.array(
            [[math.nan if value is None else value for value in row] for row in rows],
            dtype=np.int64 if kinds == (int,) else np.float64,
        )
    except OverflowError as error:
        raise InputError(f"'{where}.{key}' contains a number that is too large.") from error


def _time(container, key: str, where: str) -> datetime:
    text = _get(container, key, str, where)
    try:
        value = datetime.fromisoformat(text)
    except ValueError as error:
        raise InputError(f"'{where}.{key}' is not an ISO 8601 time.") from error
    if value.utcoffset() is None:
        raise InputError(f"'{where}.{key}' needs an explicit UTC offset.")
    return value


def _stage(gauge, name: str, observed: datetime) -> Stage:
    where = f"gauge.{name}"
    record = _get(gauge, name, dict, "gauge")
    try:
        day = date.fromisoformat(_get(record, "date", str, where))
    except ValueError as error:
        raise InputError(f"'{where}.date' is not an ISO 8601 date.") from error
    offset = _get(gauge, "day_utc_offset_hours", int, "gauge")
    if not -12 <= offset <= 14:
        raise InputError("'gauge.day_utc_offset_hours' must be between -12 and 14.")
    if observed.astimezone(timezone(timedelta(hours=offset))).date() != day:
        raise InputError(f"'{where}.date' is not the day of the satellite observation.")
    return Stage(
        day=day,
        stage_cm=Decimal(str(_get(record, "stage_cm", (int, float), where))),
        meaning=_get(gauge, "meaning", str, "gauge"),
        zero_m=Decimal(str(_get(gauge, "zero_m", (int, float), "gauge"))),
        zero_reference=_get(gauge, "zero_reference", str, "gauge"),
        zero_verified_for_day=_get(record, "zero_verified", bool, where),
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
        root = json.loads(raw, parse_constant=_reject_constant, object_pairs_hook=_unique_keys)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as error:
        raise InputError("Scenario file is not valid JSON.") from error
    return _build(root, hashlib.sha256(raw).hexdigest())


def _build(root, digest: str) -> Scenario:
    title = _get(root, "title", str, "scenario")
    spec = _get(root, "grid", dict, "scenario")
    number = (int, float)
    grid = Grid(
        crs=_get(spec, "crs", str, "grid"),
        xmin=float(_get(spec, "xmin", number, "grid")),
        ymax=float(_get(spec, "ymax", number, "grid")),
        cell_m=float(_get(spec, "cell_m", number, "grid")),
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

    observations, times = {}, {}
    for name in ("reference", "event"):
        where = f"optical.{name}"
        record = _get(data["optical"], name, dict, "optical")
        times[name] = _time(record, "acquired_at", where)
        observations[name] = Observation.from_digital_numbers(
            green_dn=_array(record, "green_dn", where, grid.shape, (int,)),
            nir_dn=_array(record, "nir_dn", where, grid.shape, (int,)),
            band_flagged=_array(record, "band_flagged", where, grid.shape, (int,)),
            scl=_array(record, "scl", where, grid.shape, (int,)),
            green_offset=_get(record, "green_offset", int, where),
            nir_offset=_get(record, "nir_offset", int, where),
            quantification=_get(record, "quantification", int, where),
        )
    if times["reference"] == times["event"]:
        raise InputError("Reference and event observations have the same time.")

    terrain_reference = manifests["terrain"]["vertical_reference"]
    if terrain_reference != SYNTHETIC_HEIGHT:
        raise InputError("Terrain vertical reference is not the synthetic height system.")
    terrain = _array(data["terrain"], "height_m", "terrain", grid.shape, (int, float, type(None)))
    gauge = data["gauge"]
    stages = {name: _stage(gauge, name, times[name]) for name in times}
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
            float(_get(gauge, "x", number, "gauge")),
            float(_get(gauge, "y", number, "gauge")),
        ),
        terrain=terrain,
        terrain_qualifies=bool(
            np.isfinite(terrain).sum() * 100 >= MIN_TERRAIN_COVERAGE_PCT * terrain.size
        ),
        building=parse_polygon(_get(data["building"], "polygon", list, "building")),
        manifests=manifests,
    )
