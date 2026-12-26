"""Add synthetic flood columns to a copy of an Excel portfolio, and report on the result.

Every number comes from an invented provider file. Contract: EF-028 v1.0 with A1 to A3.
"""

import gc
import json
import os
import re
import secrets
import stat
import unicodedata
import warnings
from decimal import Decimal
from functools import lru_cache
from io import BytesIO
from itertools import pairwise
from typing import NamedTuple

import openpyxl
from openpyxl.cell.cell import Cell
from openpyxl.styles.numbers import is_date_format

from eestifloodrisk.workbook import (
    MAX_COLUMN,
    Package,
    RefusalError,
    Sheet,
    differs,
    restore,
    set_number,
    set_text,
)

LABEL = "SYNTHETIC - NOT A REAL ESTIMATE"
YEARS = (1, 3, 5, 10, 15, 20, 30)
SIDES = ("LOW", "CENTRAL", "HIGH")
COLUMNS = (
    *("EFR_BASIS", "EFR_BASIS_AREA", "EFR_BASIS_REASON", "EFR_STATUS", "EFR_SEGMENT"),
    *(f"EFR_P{years:02}_{side}" for years in YEARS for side in SIDES),
    *("EFR_PERIL", "EFR_SOURCE", "EFR_MODEL_VERSION", "EFR_DATA_KIND"),
)
MAX_FILE = {"input": 20_000_000, "map": 65_536, "provider": 20_000_000}
MAX_DATA_ROWS = 40_000
MAX_CELLS = 2_000_000
MESSAGES = {
    "USAGE": "The command line is not valid. See --help.",
    "PATH": "A file path is not allowed, or an output already exists.",
    "INPUT_READ": "An input file cannot be read.",
    "INPUT_LIMIT": "An input is larger than this version allows.",
    "INPUT_FORMAT": "The portfolio is not a plain, unencrypted .xlsx file.",
    "MAP_INVALID": "The column map is not complete and exact.",
    "PROVIDER_INVALID": "The provider file is not complete and exact.",
    "INPUT_FEATURE": "The workbook uses an Excel feature that this version cannot keep.",
    "SHEET": "The sheet is not in the workbook.",
    "COLUMNS": "The columns do not match the map, or there is no room for new ones.",
    "MAPPED_CELLS": "A mapped column holds a formula, an error, a date or merged cells.",
    "CHECK_FAILED": "The new workbook did not match the original, so nothing was written.",
    "WRITE": "The output could not be written.",
    "INTERNAL": "The program failed.",
}
WARNINGS = (
    "Saved formula results were removed. Excel calculates them again on opening.",
    "Helper parts that Excel can rebuild were dropped.",
    "Numbers with more than 17 significant digits were rounded.",
    "Formulas that refer to whole rows now include the added columns.",
)


# --- Paths and files ---


def check_path(path: str) -> str:
    """The text rule for paths. It never asks the file system, so it is equal on every system."""
    drive = re.match(r"[A-Za-z]:[\\/]", path)
    if (
        not 1 <= len(path) <= 1024
        or re.search(r"[\x00-\x1f\x7f\ud800-\udfff]", path)
        or re.match(r"[\\/]{2}", path)
        or "://" in path
        or path.startswith("/vsi")
        or ":" in (path[2:] if drive else path)
    ):
        raise RefusalError("PATH")
    return path


def _check_input(path: str) -> None:
    try:
        regular = stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        regular = False
    if not regular:
        raise RefusalError("PATH")


def new_place(path: str) -> tuple:
    """Where a new file or folder will be. Equal for two spellings of one place."""
    folder, name = os.path.split(path)
    folder = folder or os.curdir
    if not name or os.path.lexists(path) or not os.path.isdir(folder):
        raise RefusalError("PATH")
    return os.path.normcase(os.path.realpath(folder)), os.path.normcase(name)


def _read(path: str, limit: int) -> bytes:
    """At most one byte more than the limit, so that a larger file is noticed."""
    try:
        with open(path, "rb") as file:
            return file.read(limit + 1)
    except OSError:
        raise RefusalError("INPUT_READ") from None


class _Outputs:
    """Two new files that appear together or not at all."""

    def __init__(self, *paths: str):
        self._paths = paths
        self.temporary = [
            os.path.join(os.path.dirname(path), f".efr-{secrets.token_hex(12)}.tmp")
            for path in paths
        ]
        self._published = []

    def __enter__(self):
        return self

    def publish(self) -> None:
        for source, target in zip(self.temporary, self._paths, strict=True):
            if os.name == "nt":
                os.rename(source, target)  # refuses an existing target
                self._published.append(target)
            else:
                os.link(source, target)  # refuses an existing target
                self._published.append(target)
                os.unlink(source)

    def __exit__(self, kind, _error, _trace):
        for path in (*self.temporary, *(self._published if kind else ())):
            try:
                os.unlink(path)
            except OSError:
                pass


# --- Text and JSON ---


def comparable(value) -> str:
    """The form in which names and ids are compared: contract section 5.3."""
    if value is None:
        return ""
    if isinstance(value, bool):
        text = str(value)
    elif isinstance(value, int | float):
        text = str(int(value)) if value == int(value) else format(Decimal(repr(value)), "f")
    else:
        text = " ".join(unicodedata.normalize("NFC", value).split())
    return unicodedata.normalize("NFC", text.casefold())


def _unique(pairs: list) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def _no_constant(_):
    raise ValueError


def _json(data: bytes, code: str) -> dict:
    try:
        # json refuses a byte order mark by itself.
        value = json.loads(
            data.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_no_constant
        )
    except (ValueError, RecursionError):
        raise RefusalError(code) from None
    if type(value) is not dict:
        raise RefusalError(code)
    return value


_NOT_STORABLE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def _is_text(value, longest: int) -> bool:
    """A text that an Excel cell can hold."""
    return type(value) is str and 1 <= len(value) <= longest and not _NOT_STORABLE.search(value)


# --- The column map ---

_MAPPED = ("row_id", "county", "municipality", "segment", "building_key")


class ColumnMap(NamedTuple):
    header_row: int
    headers: dict  # field: header text as compared, or None
    segments: dict  # cell text as compared: segment


def read_map(data: bytes) -> ColumnMap:
    raw = _json(data, "MAP_INVALID")
    headers = {field: raw.get(field) for field in _MAPPED}
    segments = raw.get("segment_values")
    valid = (
        raw.keys() == {"map_version", "header_row", "segment_values", *_MAPPED}
        and type(raw["map_version"]) is int
        and raw["map_version"] == 1
        and type(raw["header_row"]) is int
        and 1 <= raw["header_row"] <= 100
        and headers["row_id"] is not None
        and all(h is None or (type(h) is str and comparable(h)) for h in headers.values())
        and type(segments) is dict
        and all(value in ("RESIDENTIAL", "COMMERCIAL") for value in segments.values())
    )
    if not valid:
        raise RefusalError("MAP_INVALID")
    compared = {comparable(key): value for key, value in segments.items()}
    if "" in compared or len(compared) != len(segments):
        raise RefusalError("MAP_INVALID")
    headers = {field: h and comparable(h) for field, h in headers.items()}
    return ColumnMap(raw["header_row"], headers, compared)


# --- The provider ---


class Entry(NamedTuple):
    name: str  # as the provider spells it
    status: str
    values: tuple  # low, central and high for each number of years; None is empty
    county: str | None = None
    municipality: str | None = None


class Provider(NamedTuple):
    peril: str
    source: str
    model_version: str
    nation: Entry
    counties: dict
    municipalities: dict
    buildings: dict


_LISTS = {"MODELLED": ("low", "central", "high"), "BOUNDED": ("low", "high"), "UNSUPPORTED": ()}


def _entry(name: str, raw, places: tuple = ()) -> Entry:
    status = raw.get("status") if type(raw) is dict else None
    if type(status) is not str or status not in _LISTS:
        raise RefusalError("PROVIDER_INVALID")
    lists = _LISTS[status]
    if raw.keys() != {"status", *places, *lists}:
        raise RefusalError("PROVIDER_INVALID")
    for field in lists:
        values = raw[field]
        if (
            type(values) is not list
            or len(values) != len(YEARS)
            or any(type(value) not in (int, float) for value in values)
            or not all(0 <= value <= 1 for value in values)
            or any(a > b for a, b in pairwise(values))
        ):
            raise RefusalError("PROVIDER_INVALID")
    for lower, upper in pairwise(lists):
        if any(a > b for a, b in zip(raw[lower], raw[upper], strict=True)):
            raise RefusalError("PROVIDER_INVALID")
    located = [raw[place] for place in places]
    if not all(_is_text(place, 32_767) and comparable(place) for place in located):
        raise RefusalError("PROVIDER_INVALID")
    empty = [None] * len(YEARS)
    columns = [raw.get(side.lower(), empty) for side in SIDES]
    values = tuple(value for years in zip(*columns, strict=True) for value in years)
    return Entry(name, status, values, *map(comparable, located))


def _entries(raw, places: tuple) -> dict:
    if type(raw) is not dict:
        raise RefusalError("PROVIDER_INVALID")
    result = {}
    for name, value in raw.items():
        key = comparable(name)
        if not key or key in result or not _is_text(name, 32_767):
            raise RefusalError("PROVIDER_INVALID")
        result[key] = _entry(name, value, places)
    return result


def read_provider(data: bytes) -> Provider:
    raw = _json(data, "PROVIDER_INVALID")
    texts = ("peril", "source", "model_version")
    fields = {"provider_version", "data_kind", "nation", "counties", "municipalities", "buildings"}
    if (
        raw.keys() != {*fields, *texts}
        or type(raw["provider_version"]) is not int
        or raw["provider_version"] != 1
        or raw["data_kind"] != "SYNTHETIC"
        or not all(_is_text(raw[field], 200) for field in texts)
    ):
        raise RefusalError("PROVIDER_INVALID")
    return Provider(
        *(raw[field] for field in texts),
        nation=_entry("Estonia", raw["nation"]),
        counties=_entries(raw["counties"], ()),
        municipalities=_entries(raw["municipalities"], ("county",)),
        buildings=_entries(raw["buildings"], ("county", "municipality")),
    )


def assess(provider: Provider, county: str, municipality: str, building: str) -> tuple:
    """Return (basis, reason, entry) for one row. The arguments are compared texts, "" if empty."""
    home = provider.buildings.get(building)
    town = provider.municipalities.get(municipality)
    county_known = county in provider.counties
    if (
        (home and town and home.municipality != municipality)
        or (home and county_known and home.county != county)
        or (town and county_known and town.county != county)
    ):
        return "NATIONAL_AVERAGE", "LOCATION_CONFLICT", provider.nation
    passed = []
    for level, basis, key, entry in (
        ("BUILDING", "BUILDING", building, home),
        ("MUNICIPALITY", "MUNICIPALITY_AVERAGE", municipality, town),
        ("COUNTY", "COUNTY_AVERAGE", county, provider.counties.get(county)),
    ):
        if entry and entry.status != "UNSUPPORTED":
            return basis, "; ".join(passed) or "MATCHED", entry
        why = "UNSUPPORTED" if entry else "NOT_FOUND" if key else "MISSING"
        passed.append(f"{level}_{why}")
    return "NATIONAL_AVERAGE", "; ".join(passed), provider.nation


# --- The workbook ---


def _find_columns(sheet, original: Sheet, columns: ColumnMap) -> dict:
    """The column number of each mapped field, or None."""
    if original.last_column + len(COLUMNS) > MAX_COLUMN:
        raise RefusalError("COLUMNS")
    places = {}
    for column in range(1, original.last_column + 1):
        cell = sheet._cells.get((columns.header_row, column))
        if cell is not None and cell.data_type in ("s", "n", "b"):
            key = comparable(_value(cell))
            places.setdefault(key, []).append(column)
            if key.startswith("efr_"):
                raise RefusalError("COLUMNS")
    result = {}
    for field, header in columns.headers.items():
        found = [None] if header is None else places.get(header, ())
        if len(found) != 1:
            raise RefusalError("COLUMNS")
        result[field] = found[0]
    return result


def _check_mapped_cells(sheet, original: Sheet, places: dict, rows: range) -> None:
    used = {column for column in places.values() if column}
    for top, left, bottom, right in (*original.merged, *original.arrays):
        if top < rows.stop and bottom >= rows.start and any(left <= c <= right for c in used):
            raise RefusalError("MAPPED_CELLS")
    dates = {}
    for column in used:
        for row in rows:
            cell = sheet._cells.get((row, column))
            if cell is None or cell.value is None:
                continue
            kind = cell.data_type
            if kind == "n":
                code = cell.number_format
                if code not in dates:
                    dates[code] = is_date_format(code)
                kind = "d" if dates[code] else "n"
            if kind in ("f", "e", "d"):
                raise RefusalError("MAPPED_CELLS")


def _add_columns(
    sheet, original: Sheet, places: dict, columns: ColumnMap, provider: Provider, rows: range
) -> None:
    cells = sheet._cells
    first = original.last_column + 1
    end = first - 1

    def new_cell(row: int, offset: int) -> Cell:
        cell = cells[row, first + offset] = Cell(sheet, row, first + offset)
        return cell

    for offset, name in enumerate(COLUMNS):
        set_text(new_cell(columns.header_row, offset), name)
    sample = Cell(sheet, 1, 1)
    sample.number_format = "0.0%"
    percent = sample._style  # one object for all, because every cell would need its own memory
    with_data = {row for (row, column), cell in cells.items() if column <= end and _content(cell)}
    # The provider is the same for all rows, so equal places give equal results.
    find = lru_cache(maxsize=None)(lambda *keys: assess(provider, *keys))
    last = (provider.peril, provider.source, provider.model_version, LABEL)
    fields = ("county", "municipality", "building_key", "segment")
    for row in rows:
        if row not in with_data:
            continue
        found = (cells.get((row, places[field])) if places[field] else None for field in fields)
        *keys, segment = (comparable(_value(cell)) for cell in found)
        basis, reason, entry = find(*keys)
        segment = columns.segments.get(segment, "UNKNOWN")
        for offset, text in enumerate((basis, entry.name, reason, entry.status, segment)):
            set_text(new_cell(row, offset), text)
        for offset, value in enumerate(entry.values, 5):
            if value is not None:
                cell = new_cell(row, offset)
                set_number(cell, value)
                cell._style = percent
        for offset, text in enumerate(last, len(COLUMNS) - len(last)):
            set_text(new_cell(row, offset), text)


def _value(cell):
    """The value of a cell. Numbers with many digits are held as text: see exact_number."""
    if cell is None:
        return None
    value = cell.value
    return float(value) if cell.data_type == "n" and isinstance(value, str) and value else value


def _content(cell) -> bool:
    """Whether a cell holds a value or a formula. An empty text is not content."""
    return cell._value is not None and not (isinstance(cell._value, str) and not len(cell._value))


def _write_workbook(
    data: bytes,
    package: Package,
    original: Sheet,
    columns: ColumnMap,
    provider: Provider,
    rows: range,
    target: str,
) -> dict:
    """Save the workbook with the new columns. Return the mapped columns."""
    try:
        book = openpyxl.load_workbook(BytesIO(data))
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, OSError):
        raise RefusalError("INPUT_FORMAT") from None  # settings that Excel itself would not write
    restore(book, package)
    sheet = book[original.name]
    places = _find_columns(sheet, original, columns)
    _check_mapped_cells(sheet, original, places, rows)
    _add_columns(sheet, original, places, columns, provider, rows)
    try:
        book.save(target)
    except OSError:
        raise RefusalError("WRITE") from None
    return places


def _saved(path: str) -> bytes:
    try:
        with open(path, "rb") as file:
            return file.read()
    except OSError:
        raise RefusalError("WRITE") from None


def _check_output(package: Package, original: Sheet, output: bytes, rows: range, header: int):
    first = original.last_column + 1
    try:
        saved = Package(output, limited=False)
        added = range(first, first + len(COLUMNS))
        wrong = differs(package, saved, original, added, {header, *rows}) or saved.unknown
    except RefusalError:
        wrong = True
    if wrong:
        raise RefusalError("CHECK_FAILED")


def run(options, write) -> None:
    """The portfolio command. write puts the closing text on stdout, or raises an exception."""
    from eestifloodrisk.portfolio_report import build_report, read_output

    inputs = (options.input, options.map, options.provider)
    outputs = (options.out, options.report)
    for path in (*inputs, *outputs):
        check_path(path)
    for path in inputs:
        _check_input(path)
    if new_place(options.out) == new_place(options.report):
        raise RefusalError("PATH")

    data, map_data, provider_data = (
        _read(path, limit) for path, limit in zip(inputs, MAX_FILE.values(), strict=True)
    )
    for content, limit in zip((data, map_data, provider_data), MAX_FILE.values(), strict=True):
        if len(content) > limit:
            raise RefusalError("INPUT_LIMIT")
    if not options.input.lower().endswith(".xlsx"):
        raise RefusalError("INPUT_FORMAT")

    package = Package(data)
    columns = read_map(map_data)
    provider = read_provider(provider_data)
    original = next((s for s in package.sheets if s.name == options.sheet), None)
    if original is None:
        raise RefusalError("SHEET")
    rows = range(columns.header_row + 1, original.last_content + 1)
    cells = sum(s.last_row * s.last_column for s in package.sheets)
    cells += original.last_row * len(COLUMNS)
    if len(rows) > MAX_DATA_ROWS or cells > MAX_CELLS:
        raise RefusalError("INPUT_LIMIT")

    present = (
        *(package.formulas, package.helper_parts),
        *(package.long_numbers, package.row_references),
    )
    notes = [text for text, applies in zip(WARNINGS, present, strict=True) if applies]
    with _Outputs(*outputs) as files:
        places = _write_workbook(
            data, package, original, columns, provider, rows, files.temporary[0]
        )
        gc.collect()  # the workbook is large and full of cycles; the check needs its memory
        output = _saved(files.temporary[0])
        _check_output(package, original, output, rows, columns.header_row)
        result = read_output(
            output, original.name, rows, original.last_column, places["row_id"], provider
        )
        report = build_report(result, notes)
        try:
            report.save(files.temporary[1])
            files.publish()
        except OSError:
            raise RefusalError("WRITE") from None
        lines = [
            "Wrote the workbook and the report. Synthetic data only.",
            f"Rows with data: {result.rows}",
            *(f"Warning: {text}" for text in notes),
        ]
        try:
            write("".join(f"{line}\n" for line in lines))
        except (OSError, ValueError, AttributeError):
            raise RefusalError("WRITE") from None


def quietly(command, *arguments) -> None:
    """Run a command without the messages of libraries, which can name cells."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        command(*arguments)
