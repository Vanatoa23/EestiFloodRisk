"""Historical water at one place, from one local JRC Global Surface Water occurrence tile.

This is observed water only: not a hazard map, a forecast or a probability of flooding.

The file is not trusted. Its size and digest must match a manifest, tifffile sees it only through
a reader with limits, and every block is checked before tifffile decodes it. The first check that
fails decides the answer, and no message repeats anything from the input. Nothing here uses the
network, and tifffile is imported only when a tile is opened.
"""

import hashlib
import io
import json
import logging
import math
import os
import re
import stat
import sys
import warnings
import zlib
from contextlib import contextmanager, suppress
from datetime import date
from decimal import Decimal
from fractions import Fraction

from eestifloodrisk.decimals import parse_decimal
from eestifloodrisk.errors import InputError

SOURCE_URL = (
    "https://s3.waw4-1.cloudferro.com/swift/v1/global-surface-water/download2024/Aggregated/"
    "VER1-5/occurrence/occurrence_20E_60N_v1_5_2024.tif"
)
EDITION = "v1.5"
# The tile this project holds. The digest is its own record: the publisher gave none.
RECORDED_BYTES = 58_922_360
RECORDED_SHA256 = "69bb2c6ea7f0ebb815b9d3fa3c29ba593f2cc430f9ca6615f7c8650190c50881"

WEST, EAST = Decimal("21.5"), Decimal("28.3")  # a project box, not a border
SOUTH, NORTH = Decimal("57.4"), Decimal("59.9")

SIDE, TILE = 40_000, 1_024  # cells
ACROSS = 40  # tiles in one row of tiles
CELLS_PER_DEGREE = 4_000
ROWS_AROUND, COLUMNS_AROUND = 2, 3

MAX_PATH = 1_024
MAX_MANIFEST = 16_384
MAX_FILE = 64 * 1024 * 1024
MAX_METADATA_READ, MAX_METADATA = 131_072, 4_194_304
MAX_PAGES = 16
MAX_BLOCK = 2_097_152
PIECE = 1_048_576

# What tifffile 2026.12.12 logs when it leaves out a tag that it cannot read.
SKIPPED_TAG = "<TiffTag.fromfile> raised"
SKIPPED_TAG_CODE = re.compile(r"""\(['"]<tifffile\.TiffTag ([0-9]+) @""")

MESSAGES = {
    "USAGE": "The command line is not valid. See --help.",
    "COORDINATE": "A coordinate is not a plain decimal number.",
    "OUTSIDE_AREA": "The place is outside longitude 21.5 to 28.3 and latitude 57.4 to 59.9. "
    "Give longitude first.",
    "MANIFEST_PATH": "The manifest must be a regular local file.",
    "MANIFEST_READ": "The manifest cannot be read or is over 16 KiB.",
    "MANIFEST_INVALID": "The manifest is not complete and exact.",
    "TILE_PATH": "The tile must be a regular local file with an absolute path.",
    "TILE_READ": "The tile cannot be read.",
    "TILE_SIZE": "The tile size differs from the manifest.",
    "TILE_DIGEST": "The tile SHA-256 differs from the manifest.",
    "TIFF_LIMIT": "The tile metadata is too large.",
    "TIFF_UNREADABLE": "The tile is not a readable TIFF.",
    "PAGES": "The tile does not have the expected pages.",
    "IMAGE": "The tile does not have the expected image size or type.",
    "CRS": "The tile does not use the expected coordinate system.",
    "SCALE": "The tile does not have the expected cell size.",
    "ORIGIN": "The tile does not have the expected origin.",
    "NODATA": "The tile does not have the expected no-data value.",
    "LAYOUT": "The tile does not have the expected internal layout.",
    "TILE_DATA": "A block of the tile is missing, too large or damaged.",
    "RESERVED_VALUE": "The tile holds a value with no defined meaning here.",
    "OUTPUT": "The answer could not be written.",
    "INTERNAL": "The program failed.",
}

NOTES = (
    "This is historical observed water, not flood risk, a forecast or a probability of flooding.",
    "It does not separate floods from permanent or seasonal water.",
    "A percentage is a long-term average over months with valid satellite observations, "
    "not a share of years.",
    "Ice and cloud leave no valid observation, so floods can be missing.",
    "A value of 0 does not prove that the ground was never under water.",
    "Positions can be wrong by one 30 m cell or more, so the surrounding cells matter too.",
    "Landsat Collection 1 is used to 2021 and Collection 2 after that, "
    "with a position offset between them.",
)
ATTRIBUTION = "Source: EC JRC/Google"
CITATION = "Pekel et al. (2016), Nature 540, 418-422, doi:10.1038/nature20584"
NOT_RECORDED = (
    "Warning: this file is not the recorded JRC tile, so these values are not JRC results."
)


class Refusal(Exception):  # noqa: N818 (a refusal is an answer, not a fault)
    """No result can be given. The code names the first check that failed."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def require(condition: bool, code: str) -> None:
    if not condition:
        raise Refusal(code)


# --- The command. ---


def refuse(code: str) -> int:
    """Say why there is no answer. If stderr does not take the line, only the exit code says it."""
    deliver("stderr", f"Cannot give a result. [{code}] {MESSAGES[code]}\n")
    return 2


def deliver(name: str, text: str) -> bool:
    """Write and flush a whole text to `stdout` or `stderr`. False if any of it was not written."""
    stream = getattr(sys, name)
    if stream is None:
        return False
    raw = getattr(stream, "buffer", None)
    try:
        if isinstance(raw, io.RawIOBase):
            # Python runs with -u: a write can stop part way without an error, and the text layer
            # would not notice. A buffer writes the rest or fails. Encoding, escapes and line ends
            # stay as they are.
            whole = io.TextIOWrapper(io.BufferedWriter(raw), stream.encoding, stream.errors)
            whole.write(text)
            whole.flush()
            whole.detach().detach()  # leaves the stream open
        else:
            stream.write(text)
            stream.flush()
    except Exception:  # whatever went wrong, the text is not out
        # Python would flush again while it shuts down, and report that. Closing the lowest layer
        # drops the text that still waits above it.
        setattr(sys, name, None)
        with suppress(Exception):
            getattr(raw, "raw", raw).close()
        return False
    return True


def command(longitude: str, latitude: str, manifest: str, form: str) -> int:
    """Print the answer and return the exit code. The coordinates are still text."""
    try:
        result = water_history(longitude, latitude, manifest)
        text = to_json(result) if form == "json" else to_text(result)
    except Refusal as refusal:
        return refuse(refusal.code)
    except Exception:  # a traceback could show a path or a coordinate
        return refuse("INTERNAL")
    return 0 if deliver("stdout", text) else refuse("OUTPUT")


def water_history(longitude: str, latitude: str, manifest: str) -> dict:
    try:
        lon, lat = parse_decimal(longitude), parse_decimal(latitude)
    except InputError:
        raise Refusal("COORDINATE") from None
    require(WEST <= lon < EAST and SOUTH < lat <= NORTH, "OUTSIDE_AREA")
    record = read_manifest(manifest)
    row, column = cell(lon, lat)
    return describe(record, read_window(record, row, column))


def cell(lon: Decimal, lat: Decimal) -> tuple[int, int]:
    """Row and column of the cell that holds the place. A cell owns its west and north edges."""
    column = math.floor((Fraction(lon) - 20) * CELLS_PER_DEGREE)
    row = math.floor((60 - Fraction(lat)) * CELLS_PER_DEGREE)
    return row, column


# --- Files. ---


def is_plain_local(text: str) -> bool:
    """The path rule on the text alone, the same on every system. Both slashes separate."""
    if not 1 <= len(text) <= MAX_PATH or re.search(r"[\x00-\x1f\x7f\ud800-\udfff]", text):
        return False
    path = text.replace("\\", "/")
    if path.startswith(("//", "/vsi")) or "://" in path:
        return False
    return ":" not in re.sub(r"\A[A-Za-z]:/", "", path)


def is_absolute(text: str) -> bool:
    """For a text that passed is_plain_local, where a colon can only follow a drive letter."""
    return text[1:2] == ":" if os.name == "nt" else text.startswith("/")


def open_regular(path: str, kind: str):
    """Open a file once, unbuffered. `kind` is MANIFEST or TILE."""
    try:
        found = os.lstat(path)  # before opening, because opening a FIFO would wait
    except (OSError, ValueError):
        raise Refusal(f"{kind}_PATH") from None
    require(stat.S_ISREG(found.st_mode), f"{kind}_PATH")
    try:
        return open(path, "rb", buffering=0)
    except OSError:
        raise Refusal(f"{kind}_READ") from None


def read_up_to(file, size: int) -> bytes:
    data = b""
    while len(data) < size and (piece := file.read(size - len(data))):
        data += piece
    return data


def read_manifest(path: str) -> dict:
    require(is_plain_local(path), "MANIFEST_PATH")
    with open_regular(path, "MANIFEST") as file:
        try:
            regular = stat.S_ISREG(os.fstat(file.fileno()).st_mode)
            require(regular, "MANIFEST_PATH")
            raw = read_up_to(file, MAX_MANIFEST + 1)
        except OSError:
            raise Refusal("MANIFEST_READ") from None
    require(len(raw) <= MAX_MANIFEST, "MANIFEST_READ")
    try:
        record = json.loads(
            raw.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_no_constant
        )
    except (ValueError, RecursionError):
        raise Refusal("MANIFEST_INVALID") from None
    require(_is_exact(record), "MANIFEST_INVALID")
    require(is_plain_local(record["path"]) and is_absolute(record["path"]), "TILE_PATH")
    return {**record, "sha256": record["sha256"].lower()}


def _unique(pairs: list) -> dict:
    found = dict(pairs)
    if len(found) != len(pairs):
        raise ValueError("a name is given twice")
    return found


def _no_constant(_text: str):
    raise ValueError("NaN and Infinity are not JSON")


def _is_exact(record) -> bool:
    """Exactly the seven fields, each with the right type and form. Not the path rule."""
    fields = {
        "manifest_version": lambda v: type(v) is int and v == 1,
        "path": lambda v: isinstance(v, str),
        "bytes": lambda v: type(v) is int and 1 <= v <= MAX_FILE,
        "sha256": lambda v: isinstance(v, str) and re.fullmatch(r"[0-9A-Fa-f]{64}", v),
        "source_url": lambda v: v == SOURCE_URL,
        "edition": lambda v: v == EDITION,
        "retrieved_at": _is_date,
    }
    if not isinstance(record, dict) or set(record) != set(fields):
        return False
    return all(check(record[name]) for name, check in fields.items())


def _is_date(value) -> bool:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def check_file(file, record: dict) -> None:
    """The open file is a regular file with the size and digest of the manifest. Rewinds it."""
    size = record["bytes"]
    digest = hashlib.sha256()
    left = size + 1  # one byte more than expected, to notice a file that grew
    try:
        found = os.fstat(file.fileno())
        require(stat.S_ISREG(found.st_mode), "TILE_PATH")
        require(found.st_size == size, "TILE_SIZE")
        while left and (piece := file.read(min(left, PIECE))):
            digest.update(piece)
            left -= len(piece)
        file.seek(0)
    except OSError:
        raise Refusal("TILE_READ") from None
    require(left == 1, "TILE_SIZE")
    require(digest.hexdigest() == record["sha256"], "TILE_DIGEST")


# --- The TIFF. tifffile reads its structure; this code only compares what tifffile found. ---


class BoundedReader:
    """What tifffile sees of the file: read only, with a limit on each read and on their sum.

    tifffile catches many exceptions, so the first failure is kept and every later read fails.
    """

    def __init__(self, file) -> None:
        self._file = file
        self._left = MAX_METADATA
        self.failure: str | None = None

    def seek(self, offset: int, whence: int = os.SEEK_SET) -> int:
        return self._file.seek(offset, whence)

    def tell(self) -> int:
        return self._file.tell()

    def read(self, size: int | None = -1) -> bytes:
        allowed = size is not None and 0 <= size <= min(MAX_METADATA_READ, self._left)
        if self.failure is None and not allowed:
            self.failure = "TIFF_LIMIT"
        if self.failure is not None:
            raise OSError("reading has stopped")
        self._left -= size
        try:
            return read_up_to(self._file, size)
        except OSError:
            self.failure = "TILE_READ"
            raise


@contextmanager
def quiet():
    """Keep tifffile's log records and Python's warnings away from stderr.

    Gives the set of tag codes that tifffile reports as skipped, with None for one it does not name.
    """
    logger = logging.getLogger("tifffile")
    skipped = set()

    def note(record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if message.startswith(SKIPPED_TAG):
            code = SKIPPED_TAG_CODE.search(message)
            skipped.add(int(code[1]) if code else None)
        return False  # the record goes no further

    logger.addFilter(note)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            yield skipped
    finally:
        logger.removeFilter(note)


@contextmanager
def reading_metadata(reader: BoundedReader):
    """Turn every failure into its code. A failed read wins over what it led to."""
    try:
        yield
    except Exception as error:
        if reader.failure is None and isinstance(error, (Refusal, MemoryError)):
            raise
        raise Refusal(reader.failure or "TIFF_UNREADABLE") from None
    if reader.failure is not None:  # tifffile caught the exception
        raise Refusal(reader.failure)


def read_window(record: dict, row: int, column: int) -> list[int]:
    """The 35 values around a cell, row by row from the north-west."""
    with open_regular(record["path"], "TILE") as file, quiet() as reported:
        check_file(file, record)
        import tifffile

        reader = BoundedReader(file)
        with reading_metadata(reader):
            # Without the special handling of three formats: it would create or load pages in
            # numbers that the file decides, before any check here.
            tif = tifffile.TiffFile(
                reader,
                name="tile",
                _multifile=False,
                is_lsm=False,
                is_scanimage=False,
                is_ndpi=False,
            )
            # Opening reads the first page. A tag that was skipped there is not absent.
            skipped = frozenset(reported)
            require(None not in skipped, "TIFF_UNREADABLE")
        with reading_metadata(reader):
            page = check_pages(tif, skipped)
            check_image(page, skipped)
            check_georeference(page, skipped)
            check_nodata(page, skipped, reader)
            offsets, counts = check_layout(page, skipped)
        # The colours do not matter here, but tifffile would not decode one kind of them (YCbCr).
        page.photometric, page.subsampling = 1, None

        cells = [
            (r, c)
            for r in range(row - ROWS_AROUND, row + ROWS_AROUND + 1)
            for c in range(column - COLUMNS_AROUND, column + COLUMNS_AROUND + 1)
        ]
        blocks = {}
        for index in sorted({block_index(r, c) for r, c in cells}):
            raw = read_block(file, record["bytes"], offsets[index], counts[index])
            blocks[index] = decode_block(page, index, raw)
        # Only now, so that a damaged block is reported before a value in another one.
        values = [int(blocks[block_index(r, c)][r % TILE, c % TILE]) for r, c in cells]
    require(all(value <= 100 or value == 255 for value in values), "RESERVED_VALUE")
    return values


def block_index(row: int, column: int) -> int:
    return (row // TILE) * ACROSS + column // TILE


def numbers(page, code: int, kind: type | tuple = (int, float)) -> tuple | None:
    """The numbers in a tag: None if it is absent, () if it holds anything of another kind."""
    tag = page.tags.get(code)
    if tag is None:
        return None
    value = tag.value
    if hasattr(value, "tolist"):  # tifffile gives a long list as an array
        value = value.tolist()
    if not isinstance(value, (tuple, list)):
        value = (value,)
    return tuple(value) if all(isinstance(v, kind) for v in value) else ()


def check_pages(tif, skipped: frozenset):
    """The full-size first page. The others must be reduced copies; they are not used."""
    pages = []
    for index in range(MAX_PAGES + 1):  # len(tif.pages) would follow a chain of any length
        try:
            pages.append(tif.pages[index])
        except IndexError:
            break
    require(1 <= len(pages) <= MAX_PAGES, "PAGES")
    require(254 not in skipped, "PAGES")
    require(numbers(pages[0], 254) in (None, (0,)), "PAGES")
    require(all(numbers(page, 254) == (1,) for page in pages[1:]), "PAGES")
    return pages[0]


def check_image(page, skipped: frozenset) -> None:
    require(skipped.isdisjoint((266, 277, 284, 339)), "IMAGE")  # those that may be absent
    require(numbers(page, 256) == (SIDE,), "IMAGE")  # width
    require(numbers(page, 257) == (SIDE,), "IMAGE")  # height
    require(numbers(page, 277) in (None, (1,)), "IMAGE")  # samples, 1 if absent
    require(numbers(page, 258) == (8,), "IMAGE")  # bits
    require(numbers(page, 339) in (None, (1,)), "IMAGE")  # unsigned
    require(numbers(page, 284) in (None, (1,)), "IMAGE")  # planar configuration
    require(numbers(page, 266) in (None, (1,)), "IMAGE")  # bit order


def check_georeference(page, skipped: frozenset) -> None:
    # Four numbers for each key: name, where the value is (0: here), how many, value.
    # Not page.geotiff_tags, which also fails for faults in tags that are checked later.
    directory = numbers(page, 34735, int) or ()
    require(len(directory) >= 4 and directory[0] == 1, "CRS")
    count = directory[3]
    require(len(directory) >= 4 * (count + 1), "CRS")  # before the count sizes anything
    keys = [directory[4 * i : 4 * i + 4] for i in range(1, count + 1)]
    for name, value in ((1024, 2), (1025, 1), (2048, 4326)):  # geographic, area, WGS 84
        require([key[1:] for key in keys if key[:1] == (name,)] == [(0, 1, value)], "CRS")

    scale = numbers(page, 33550) or ()
    require(len(scale) == 3, "SCALE")
    require(all(_near(size, 1 / CELLS_PER_DEGREE, 1e-12) for size in scale[:2]), "SCALE")

    require(skipped.isdisjoint((274, 34264)), "ORIGIN")
    tie = numbers(page, 33922) or ()
    require(len(tie) == 6 and tie[:2] == (0, 0), "ORIGIN")
    require(_near(tie[3], 20, 1e-9) and _near(tie[4], 60, 1e-9), "ORIGIN")
    require(34264 not in page.tags, "ORIGIN")  # transformation
    require(numbers(page, 274) in (None, (1,)), "ORIGIN")  # orientation


def _near(value: float, expected: float, tolerance: float) -> bool:
    return abs(value - expected) <= tolerance  # false for NaN


def check_nodata(page, skipped: frozenset, reader: BoundedReader) -> None:
    require(42113 not in skipped, "NODATA")
    tag = page.tags.get(42113)
    if tag is None:
        return
    require(tag.dtype == 2, "NODATA")  # text
    reader.seek(tag.valueoffset)  # the bytes, because tifffile also removes leading spaces
    require(reader.read(tag.count).rstrip(b"\0 ") == b"255", "NODATA")


def check_layout(page, skipped: frozenset) -> tuple[tuple, tuple]:
    """Offset and length of every block."""
    require(numbers(page, 322) == (TILE,) and numbers(page, 323) == (TILE,), "LAYOUT")
    require(numbers(page, 259) == (8,), "LAYOUT")  # compression
    require(317 not in skipped, "LAYOUT")
    require(numbers(page, 317) in (None, (1,), (2,)), "LAYOUT")  # predictor
    offsets, counts = numbers(page, 324, int) or (), numbers(page, 325, int) or ()
    require(len(offsets) == len(counts) == ACROSS * ACROSS, "LAYOUT")
    return offsets, counts


def read_block(file, file_size: int, offset: int, count: int) -> bytes:
    """One compressed block that holds exactly one tile and nothing else."""
    require(offset > 0 and 1 <= count <= MAX_BLOCK and offset + count <= file_size, "TILE_DATA")
    try:
        file.seek(offset)
        raw = read_up_to(file, count)
    except OSError:
        raise Refusal("TILE_READ") from None
    require(len(raw) == count, "TILE_DATA")
    unpacker = zlib.decompressobj()
    try:
        size = len(unpacker.decompress(raw, TILE * TILE + 1))
    except zlib.error:
        raise Refusal("TILE_DATA") from None
    # tifffile would fill a short tile, cut a long one and ignore bytes after the end.
    complete = unpacker.eof and not unpacker.unused_data and not unpacker.unconsumed_tail
    require(size == TILE * TILE and complete, "TILE_DATA")
    return raw


def decode_block(page, index: int, raw: bytes):
    try:
        values = page.decode(raw, index)[0]
    except MemoryError:
        raise
    except Exception:
        raise Refusal("TILE_DATA") from None
    require(values is not None and values.dtype == "uint8", "TILE_DATA")
    require(values.size == TILE * TILE, "TILE_DATA")
    return values.reshape(TILE, TILE)


# --- The answer. ---


def state(value: int) -> str:
    return {0: "no_water_recorded", 255: "no_data"}.get(value, "water_recorded")


def describe(record: dict, values: list[int]) -> dict:
    centre = values[len(values) // 2]
    states = [state(value) for value in values]
    water = [value for value in values if 1 <= value <= 100]
    recorded = (record["bytes"], record["sha256"]) == (RECORDED_BYTES, RECORDED_SHA256)
    return {
        "product": "historical_water_occurrence",
        "schema_version": 1,
        "source": {
            "dataset": "JRC Global Surface Water",
            "layer": "occurrence",
            "edition": EDITION,
            "period": "March 1984 to December 2024",
            "url": SOURCE_URL,
            "sha256": record["sha256"],
            "retrieved_at": record["retrieved_at"],
            "is_recorded_tile": recorded,
        },
        "centre": {"state": state(centre), "percent": centre if centre in water else None},
        "window": {
            "rows": 2 * ROWS_AROUND + 1,
            "columns": 2 * COLUMNS_AROUND + 1,
            "cells": len(values),
            "no_water_recorded": states.count("no_water_recorded"),
            "water_recorded": states.count("water_recorded"),
            "no_data": states.count("no_data"),
            "minimum_percent": min(water, default=None),
            "maximum_percent": max(water, default=None),
            "differs_from_centre": len(set(states)) > 1,
        },
        "notes": list(NOTES),
        "attribution": ATTRIBUTION,
        "citation": CITATION,
    }


def to_json(result: dict) -> str:
    return json.dumps(result, indent=2, ensure_ascii=True) + "\n"


def to_text(result: dict) -> str:
    source, centre, window = result["source"], result["centre"], result["window"]
    shown = centre["state"].replace("_", " ")
    if centre["percent"] is not None:
        shown += f" {centre['percent']}%"
    extremes = "none"
    if window["water_recorded"]:
        extremes = f"{window['minimum_percent']}% and {window['maximum_percent']}%"
    differs = "yes" if window["differs_from_centre"] else "no"
    lines = [
        "Historical water occurrence around one place",
        f"Dataset: {source['dataset']} {source['edition']}, {source['layer']}, {source['period']}",
        f"Cell containing the place: {shown}",
        f"Surrounding window: {window['rows']} rows x {window['columns']} columns, "
        f"{window['cells']} cells",
        f"  no water recorded: {window['no_water_recorded']}",
        f"  water recorded: {window['water_recorded']}",
        f"  no data: {window['no_data']}",
        f"Lowest and highest recorded occurrence: {extremes}",
        f"Any cell in a different state from the cell containing the place: {differs}",
        "Notes:",
        *(f"- {note}" for note in result["notes"]),
        result["attribution"],
        result["citation"],
    ]
    if not source["is_recorded_tile"]:
        lines.insert(0, NOT_RECORDED)
    return "\n".join(lines) + "\n"
