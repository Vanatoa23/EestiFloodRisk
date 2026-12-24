"""Turn a saved official response into a checked result and a plain text report."""

import re
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, localcontext

from eestifloodrisk import __version__
from eestifloodrisk.decimals import parse_decimal, plain
from eestifloodrisk.errors import InputError
from eestifloodrisk.manifest import check_manifest
from eestifloodrisk.stage_source import Record, parse_day, read_json, request_url

STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}")
HOURLY_COLUMNS = {
    "aegrida_nimi",
    "jaam_kood",
    "jaam_nimi",
    "timeline_ts_local",
    "timeline_ts_utc",
    "vaartus",
    "veekogu_nimi",
}
DAILY_COLUMNS = {"endDate", "parameter", "startDate", "unit", "value"}


def _day_text(text, index: int) -> date:
    try:
        return parse_day(text)
    except InputError as error:
        raise InputError(f"Row {index} has a date that is not a real YYYY-MM-DD day.") from error


def _stamp(text, index: int, which: str) -> datetime:
    if not isinstance(text, str) or not STAMP.fullmatch(text):
        raise InputError(
            f"Row {index} has a {which} time stamp that is not YYYY-MM-DDTHH:MM:SS "
            "without an offset."
        )
    try:
        moment = datetime.strptime(text, "%Y-%m-%dT%H:%M:%S")
    except ValueError as error:
        raise InputError(
            f"Row {index} has a {which} time stamp that is not a real time."
        ) from error
    if moment.minute or moment.second:
        raise InputError(
            f"Row {index} has a {which} time stamp whose minutes or seconds are not zero."
        )
    return moment


def _last_sunday(year: int, month: int) -> date:
    last_day = date(year, month, 31)  # used for March and October only
    return last_day - timedelta(days=last_day.isoweekday() % 7)


def _summer(moment: datetime) -> bool:
    start = datetime.combine(_last_sunday(moment.year, 3), time(1, 0))
    end = datetime.combine(_last_sunday(moment.year, 10), time(1, 0))
    return start <= moment < end


def _value(raw, index: int) -> Decimal | None:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, (int, Decimal)):
        raise InputError(f"Row {index} has a value that is neither a number nor null.")
    return Decimal(raw)


def _hourly_stage(value: Decimal | None, index: int) -> Decimal | None:
    if value is None:
        return None
    if not -500 <= value <= 5000:
        raise InputError(f"Row {index} is outside the plausible range of -500 to 5000 cm.")
    with localcontext(prec=60):
        if value * 1000 % 1:
            raise InputError(f"Row {index} has more than 3 decimals in the water level.")
    return value or Decimal(0)  # no "-0"


def _daily_stage(value: Decimal | None, index: int) -> int | None:
    if value is None:
        return None
    with localcontext(prec=60):
        cm = (value * 100).to_integral_value()
        if abs(value - cm / 100) > Decimal("1e-9"):
            raise InputError(f"Row {index} is not a whole number of centimetres.")
    if not -500 <= cm <= 5000:
        raise InputError(f"Row {index} is outside the plausible range of -500 to 5000 cm.")
    return int(cm)


def _hourly_row(row: dict, index: int, first: date, last: date):
    if set(row) != HOURLY_COLUMNS:
        raise InputError(f"Row {index} does not have exactly the seven hourly columns.")
    if type(row["jaam_kood"]) is not int or row["jaam_kood"] != 41025:
        raise InputError(f"Row {index} is not a reading of station 41025.")
    if (row["jaam_nimi"], row["veekogu_nimi"], row["aegrida_nimi"]) != (
        "Tartu",
        "Emajõgi",
        "WL avg",
    ):
        raise InputError(f"Row {index} does not name Tartu on the Emajõgi with series WL avg.")
    utc = _stamp(row["timeline_ts_utc"], index, "UTC")
    if not first <= utc.date() <= last:
        raise InputError(f"Row {index} is on a day outside the requested period.")
    local = _stamp(row["timeline_ts_local"], index, "local")
    if local != utc + timedelta(hours=3 if _summer(utc) else 2):
        raise InputError(
            f"Row {index} has a local time stamp that does not match the UTC stamp and offset."
        )
    value = _value(row["vaartus"], index)
    stage = _hourly_stage(value, index)
    status = "missing" if value is None else "reported"
    return utc, value, None, status, stage, True


def _daily_row(row: dict, index: int, first: date, last: date):
    if set(row) not in (DAILY_COLUMNS, DAILY_COLUMNS | {"qualityFlag"}):
        raise InputError(f"Row {index} does not have exactly the daily columns.")
    if row["parameter"] != "H" or row["unit"] != "m":
        raise InputError(f"Row {index} is not water level H in metres.")
    start = _day_text(row["startDate"], index)
    end = _day_text(row["endDate"], index)
    if start != end:
        raise InputError(f"Row {index} covers more than one day.")
    if start.year != first.year:
        raise InputError(f"Row {index} is in a different year than the requested period.")
    value = _value(row["value"], index)
    if "qualityFlag" not in row:
        flag, status = None, "reported"
    else:
        flag = row["qualityFlag"]
        if flag == "UNCHECKED":
            status = "unchecked"
        elif flag == "OUTLIER":
            status = "withheld"
        else:
            raise InputError(f"Row {index} has an unknown or null quality flag.")
    stage = _daily_stage(value, index)
    if value is None:
        status = "missing"
    return start, value, flag, status, stage, first <= start <= last


def _slots(series: str, first: date, last: date) -> list:
    slots = []
    day = first
    while day <= last:
        if series == "daily":
            slots.append((day, day.isoformat()))
        else:
            for hour in range(24):
                moment = datetime(day.year, day.month, day.day, hour)
                slots.append((moment, moment.replace(tzinfo=UTC).isoformat()))
        day += timedelta(days=1)
    return slots


def _manifest(record: Record, hourly: bool) -> dict:
    first, last = record.first.isoformat(), record.last.isoformat()
    title = "Hüdroloogiliste seireandmete aegread" if hourly else "Ajaloolised vaatlusandmed"
    return {
        "provider": "Estonian Environment Agency (Keskkonnaagentuur)",
        "title": title,
        "edition": "as served at the retrieval time; the source gives no edition number",
        "identifiers": (
            "station 41025, series WL avg" if hourly else "station SJA7331000, parameter H"
        ),
        "source_url": "https://keskkonnaportaal.ee/et/avaandmed/hudroloogilise-seire-andmestik",
        "retrieved_at": record.retrieved_at,
        "observed_at": f"{first} to {last}",
        "valid_range": f"{first} to {last}, UTC days" if hourly else f"{first} to {last}",
        "bounds": "one point: latitude 58.380022, longitude 26.726181 (hourly service)",
        "native_resolution": "1 hour" if hourly else "1 day",
        "crs": "not named by the source",
        "vertical_reference": "station zero (relative)",
        "transformation": {"not_applicable": "positions and heights are not converted"},
        "units": "cm",
        "quality_flags": (
            "none in the source; the agency replaces operational values with checked ones "
            "after the year ends and does not say here whether that has happened"
            if hourly
            else "UNCHECKED kept and marked; OUTLIER withheld; no flag means only that the "
            "source shows none"
        ),
        "missing_value": "no row, or null",
        "licence_url": "https://creativecommons.org/licenses/by/4.0/",
        "attribution": (
            "Estonian Environment Agency (Keskkonnaagentuur), "
            f"{title}, retrieved {record.retrieved_at[:10]}, CC BY 4.0, "
            "changed: selected, checked and expressed in cm"
        ),
        "retrieval_method": "GET " + record.url,
        "processing_steps": (
            "checked; one slot per hour"
            if hourly
            else "metres to whole centimetres; checked; one slot per day"
        ),
        "software_versions": f"eestifloodrisk {__version__}",
        "limitations": (
            "One station. Not a flood extent, depth or height above sea level."
            if hourly
            else "One station. Not a flood extent, depth or height above sea level. "
            "The response does not name the station; the station comes from the request."
        ),
        "verification_status": (
            "source page, units and station zero convention read on 2026-12-24; "
            "values not compared with paper records"
        ),
        "data_kind": "official",
        "permissions": {"use_locally": True, "redistribute_source": True, "publish_derived": True},
    }


def normalise(record: Record) -> dict:
    request_url(record.series, record.first, record.last)  # refuses other series and years
    rows = read_json(record.response, "The response", parse_float=parse_decimal)
    if not isinstance(rows, list):
        raise InputError("The response is not a list of readings.")
    if not rows:
        raise InputError("The response gives no readings: the list is empty.")
    series = record.series
    first, last = record.first, record.last
    by_time = {}
    outside = 0
    usable = 0
    for index, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            raise InputError(f"Row {index} is not an object.")
        if series == "hourly":
            key, value, flag, status, stage, in_period = _hourly_row(row, index, first, last)
        else:
            key, value, flag, status, stage, in_period = _daily_row(row, index, first, last)
        if key in by_time:
            old_value, old_flag = by_time[key][0], by_time[key][1]
            if old_value == value and old_flag == flag:
                raise InputError(f"Row {index} is a repeated reading of the same time.")
            raise InputError(f"Row {index} is a conflicting reading of the same time.")
        by_time[key] = (value, flag, status, stage)
        if in_period:
            if status in ("reported", "unchecked"):
                usable += 1
        else:
            outside += 1
    if usable == 0:
        raise InputError("The response gives no readings with a usable stage in the period.")
    observations = []
    counts = {
        "expected": 0,
        "reported": 0,
        "unchecked": 0,
        "withheld": 0,
        "missing": 0,
        "outside_period": outside,
    }
    lowest = highest = None
    for key, time_text in _slots(series, first, last):
        counts["expected"] += 1
        entry = by_time.get(key)
        if entry is None or entry[0] is None:
            status, stage_text, source_value = "missing", None, None
        else:
            value, _flag, status, stage = entry
            stage_text = None if status == "withheld" else plain(stage)
            source_value = f"{value:f}"
        observations.append(
            {
                "time": time_text,
                "stage_cm": stage_text,
                "status": status,
                "source_value": source_value,
                "source_unit": "cm" if series == "hourly" else "m",
            }
        )
        counts[status] += 1
        if status in ("reported", "unchecked"):
            if lowest is None or stage < lowest[1]:
                lowest = (time_text, stage)
            if highest is None or stage > highest[1]:
                highest = (time_text, stage)
    hourly = series == "hourly"
    manifest = _manifest(record, hourly)
    check_manifest("stage", manifest, manifest["crs"], "cm", data_kind="official")
    return {
        "data_kind": "official",
        "series": series,
        "first": first.isoformat(),
        "last": last.isoformat(),
        "station": "Tartu, Emajõgi",
        "meaning": (
            "Hourly mean water level, cm above the station zero"
            if hourly
            else "Daily mean water level, cm above the station zero"
        ),
        "day_definition": (
            "UTC calendar day of the time stamp"
            if hourly
            else "Not documented by the agency. In 2024 the daily values lie within 0.5 cm "
            "of the mean of the hourly values stamped 01:00 to 24:00 UTC"
        ),
        "counts": counts,
        "lowest": {"time": lowest[0], "stage_cm": plain(lowest[1])},
        "highest": {"time": highest[0], "stage_cm": plain(highest[1])},
        "height_above_sea_level": {
            "value": None,
            "reason": "The station zero is not verified for these dates, so stage cannot be "
            "converted to a height above sea level.",
        },
        "observations": observations,
        "response_sha256": record.sha256,
        "manifest": manifest,
    }


def render(result: dict) -> str:
    counts = result["counts"]
    word = "at" if result["series"] == "hourly" else "on"
    lines = [
        "OFFICIAL MEASUREMENTS. One river gauge. Not a flood map, a depth or a forecast.",
        "",
    ]

    def add(label: str, value) -> None:
        lines.append(label + " " * max(1, 11 - len(label)) + str(value))

    add("Station:", result["station"])
    add("Series:", result["meaning"])
    add("Period:", f"{result['first']} to {result['last']}")
    add("Day:", result["day_definition"])
    lines.append("")
    add("Expected:", counts["expected"])
    add("Reported:", counts["reported"])
    add("Unchecked:", counts["unchecked"])
    add("Withheld:", counts["withheld"])
    add("Missing:", counts["missing"])
    if counts["outside_period"]:
        add("Not used:", f"{counts['outside_period']} rows of the same year outside the period")
    if counts["missing"]:
        first_missing = next(o["time"] for o in result["observations"] if o["status"] == "missing")
        lines.append("First missing: " + first_missing)
    lines.append("")
    for label, slot in (("Lowest:", result["lowest"]), ("Highest:", result["highest"])):
        add(label, f"{slot['stage_cm']} cm {word} {slot['time']}")
    lines.append("")
    lines.append("Height above sea level: not given. " + result["height_above_sea_level"]["reason"])
    lines.append("")
    add("Source:", result["manifest"]["attribution"])
    add("Address:", result["manifest"]["retrieval_method"][len("GET ") :])
    add("Limits:", result["manifest"]["limitations"])
    return "\n".join(line.rstrip() for line in lines) + "\n"
