"""Location result as plain data and as readable text."""

import json
import math
import textwrap
from decimal import Decimal
from fractions import Fraction

from eestifloodrisk import METHOD_VERSION, __version__
from eestifloodrisk.decimals import plain
from eestifloodrisk.errors import InputError
from eestifloodrisk.exposure import overlap
from eestifloodrisk.gauge import distance_m
from eestifloodrisk.scenario import Scenario
from eestifloodrisk.water import (
    BOTH,
    CANDIDATE,
    NO_LONGER,
    NO_WATER,
    NON_WATER,
    SENSITIVITY_THRESHOLDS,
    THRESHOLD,
    UNKNOWN,
    WATER,
    Observation,
)

NOTICE = (
    "SYNTHETIC DEMONSTRATION. All numbers are invented to test the method. "
    "They do not describe any real place, date, river or building."
)
MEANING = (
    "This is an observation comparison, not a flood probability, water depth, "
    "damage estimate or safety statement."
)
CLASS_TEXT = {WATER: "water", NON_WATER: "non-water", UNKNOWN: "unknown"}
COMPARISON_TEXT = {
    BOTH: "water detected on both dates",
    CANDIDATE: "newly detected water candidate",
    NO_LONGER: "water no longer detected",
    NO_WATER: "no water detected on either date",
    UNKNOWN: "insufficient comparison evidence",
}
SYMBOL = {BOTH: "W", CANDIDATE: "N", NO_LONGER: "L", NO_WATER: ".", UNKNOWN: "?"}


def _date(observation: Observation, row: int, col: int) -> dict:
    index = observation.index[row, col]
    known = observation.water[row, col] != UNKNOWN
    return {
        "class": CLASS_TEXT[int(observation.water[row, col])],
        "ndwi": float(index) if known else None,
        "unknown_reason": observation.unknown_reason(row, col),
    }


def _stage(stage) -> dict:
    try:
        height, refusal = _height(stage.absolute_height_m()), None
    except InputError as error:
        height, refusal = None, str(error)
    return {
        "date": stage.day.isoformat(),
        "stage_cm_above_station_zero": float(stage.stage_cm),
        "meaning": stage.meaning,
        "water_level_m": height,
        "height_reference": stage.zero_reference,
        "conversion_refused": refusal,
    }


def build(scenario: Scenario, x: Decimal, y: Decimal) -> dict:
    grid, pair = scenario.grid, scenario.pair
    row, col = grid.cell_at(x, y)
    category, reasons = pair.evidence_at(row, col)
    height = float(scenario.terrain[row, col])
    terrain_known = scenario.terrain_qualifies and math.isfinite(height)
    terrain_reason = None
    if not scenario.terrain_qualifies:
        terrain_reason = "heights cover less than 99 % of the area"
    elif not terrain_known:
        terrain_reason = "there is no height for this cell"
    dates = {"reference": pair.reference, "event": pair.event}
    return {
        "notice": NOTICE,
        "meaning": MEANING,
        "scenario": scenario.title,
        "location": {
            "x": f"{x:f}",  # text keeps every decimal the user gave
            "y": f"{y:f}",
            "crs": grid.crs,
            "row": row,
            "column": col,
            "cell_bounds_west_south_east_north": list(grid.cell_bounds(row, col)),
            "cell_size_m": grid.cell_m,
        },
        "comparison": COMPARISON_TEXT[int(pair.comparison[row, col])],
        "evidence": {"category": category, "reasons": reasons},
        "observations": {
            name: {"acquired_at": scenario.times[name].isoformat(), **_date(dates[name], row, col)}
            for name in dates
        },
        "coverage": {
            "total_cells": pair.total_cells,
            "classified_cells": pair.known_cells,
            "gate_failures": list(pair.gate_failures),
        },
        "gauge": {
            "station": scenario.station_name,
            "distance_m": float(distance_m(x, y, *scenario.station_xy)),
            **{name: _stage(scenario.stages[name]) for name in dates},
        },
        "terrain": {
            "height_m": height if terrain_known else None,
            "height_reference": scenario.manifests["terrain"]["vertical_reference"],
            "unavailable_reason": terrain_reason,
        },
        "building_overlap": overlap(
            scenario.building,
            grid,
            pair.comparison,
            pair.reference.sensitive | pair.event.sensitive,
        ),
        "map": ["".join(SYMBOL[int(code)] for code in line) for line in pair.comparison],
        "provenance": {
            "software_version": __version__,
            "method_version": METHOD_VERSION,
            "scenario_sha256": scenario.sha256,
            "datasets": scenario.manifests,
        },
    }


def _area(square_metres: Fraction) -> str:
    """Exact text rule; JSON has the full value. Never show a real overlap as zero."""
    if square_metres == 0:
        return "0.0 m2"
    if square_metres < Fraction(1, 10):
        return "less than 0.1 m2"
    tenths = math.floor(square_metres * 10 + Fraction(1, 2))
    return f"{tenths // 10}.{tenths % 10} m2"


def _height(value: Decimal) -> str:
    """At least two decimals, and every decimal the measurement has."""
    return f"{value:.{max(2, -value.as_tuple().exponent)}f}"


def _index(value: float) -> str:
    """Shortest text, from three decimals, that stays on the same side of each threshold."""
    thresholds = (THRESHOLD, *SENSITIVITY_THRESHOLDS)
    for decimals in range(3, 18):
        text = f"{value:.{decimals}f}"
        if all((float(text) > t, float(text) < t) == (value > t, value < t) for t in thresholds):
            return text.rstrip("0").rstrip(".")
    return repr(value)


def to_json(result: dict) -> str:
    """JSON text; exact Fractions become 64-bit numbers, any other type is a TypeError."""

    def default(value):
        if isinstance(value, Fraction):
            return float(value)
        raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")

    return json.dumps(result, indent=2, sort_keys=True, allow_nan=False, default=default)


def render(result: dict) -> str:
    """Readable text. Everything except text quoted from the scenario is plain ASCII."""
    location, evidence, gauge = result["location"], result["evidence"], result["gauge"]
    lines: list[str] = []

    def paragraph(text: str, indent: str = ""):
        lines.extend(textwrap.wrap(text, 78, initial_indent=indent, subsequent_indent=indent))

    def field(label: str, text: str):
        lines.extend(
            textwrap.wrap(text, 78, initial_indent=f"  {label:<18}", subsequent_indent=" " * 20)
        )

    paragraph(result["notice"])
    lines += ["", f"RESULT: {result['comparison']}", f"EVIDENCE: {evidence['category']}"]
    for reason in evidence["reasons"]:
        paragraph(reason, "  ")
    lines.append("")
    paragraph(result["meaning"])

    lines += ["", "Location"]
    field("Point", f"x={location['x']}, y={location['y']} ({location['crs']}, metres)")
    field(
        "Cell",
        f"row {location['row'] + 1}, column {location['column'] + 1}; "
        f"{plain(location['cell_size_m'])} m x {plain(location['cell_size_m'])} m",
    )

    lines += ["", "Satellite-style observations"]
    for name, item in result["observations"].items():
        detail = (
            f"NDWI {_index(item['ndwi'])}" if item["ndwi"] is not None else item["unknown_reason"]
        )
        field(f"{name.capitalize()} date", f"{item['acquired_at']}: {item['class']} ({detail})")

    lines += ["", f"Station ({gauge['station']}, {plain(gauge['distance_m'])} m away)"]
    for name in result["observations"]:
        item = gauge[name]
        text = f"{item['date']}: {plain(item['stage_cm_above_station_zero'])} cm above station zero"
        if item["water_level_m"] is not None:
            text += f" = {item['water_level_m']} m {item['height_reference']}"
        else:
            text += f". {item['conversion_refused']}"
        field(f"{name.capitalize()} date", text)
    field("Meaning", f"{gauge['event']['meaning']} Applies at the station only.")

    terrain, building = result["terrain"], result["building_overlap"]
    lines += ["", "Ground"]
    if terrain["height_m"] is None:
        field("Height", f"unavailable: {terrain['unavailable_reason']}")
    else:
        field(
            "Height",
            f"{_height(Decimal(str(terrain['height_m'])))} m {terrain['height_reference']}",
        )

    lines += ["", "Example building in this scenario (not specific to the point)"]
    field("Footprint", _area(building["footprint_m2"]))
    field(
        "Overlap",
        f"{_area(building['newly_detected_candidate_overlap_m2'])} with newly detected water "
        f"candidates: {_area(building['of_which_not_threshold_sensitive_m2'])} usable evidence, "
        f"{_area(building['of_which_threshold_sensitive_m2'])} limited evidence",
    )
    field("Unknown", f"{_area(building['unknown_overlap_m2'])} over cells without evidence")
    field("Not covered", f"{_area(building['outside_coverage_m2'])} outside the grid")
    field("Meaning", "Shared area only. It does not show flooding inside or damage.")

    lines += ["", "Map (north up, chosen cell in brackets)"]
    for row, symbols in enumerate(result["map"]):
        cells = [
            f"[{s}]" if (row, col) == (location["row"], location["column"]) else f" {s} "
            for col, s in enumerate(symbols)
        ]
        lines.append(("  " + "".join(cells)).rstrip())
    for code, symbol in SYMBOL.items():
        lines.append(f"   {symbol}  {COMPARISON_TEXT[code]}")

    coverage = result["coverage"]
    known, total = coverage["classified_cells"], coverage["total_cells"]
    lines += ["", "Coverage and source"]
    field(
        "Classified cells",
        f"reference {known['reference']}/{total}, event {known['event']}/{total}, "
        f"both {known['joint']}/{total}",
    )
    provenance = result["provenance"]
    field("Scenario", result["scenario"])
    field("Scenario SHA-256", provenance["scenario_sha256"])
    field(
        "Version",
        f"software {provenance['software_version']}, method {provenance['method_version']}",
    )
    lines.append("  Add --format json for full provenance of every dataset.")
    return "\n".join(lines) + "\n"
