"""Synthetic GeoTIFF writer and fixtures for the historical water tests (EF-027).

Every value here is invented. The files have the full production size, and every tile that a test
does not need holds unreadable bytes, so reading more than the window makes a test fail.
Nothing here imports the product: tests run it as a user does, or in an instrumented child process.
"""

import hashlib
import json
import struct
import subprocess
import sys
import zlib
from concurrent.futures import ThreadPoolExecutor
from importlib import metadata
from types import SimpleNamespace

import numpy as np
import pytest
import tifffile

TILE = 1024
SIDE = 40_000
ACROSS = 40
BLOCKS = ACROSS * ACROSS
BACKSLASH = chr(92)
MARK = "zzmarkzz"  # appears in folders and inputs; no error may repeat it
GARBAGE = b"this is not a zlib stream"
SOURCE_URL = (
    "https:"
    "//s3.waw4-1.cloudferro.com/swift/v1/global-surface-water/download2024/Aggregated/"
    "VER1-5/occurrence/occurrence_20E_60N_v1_5_2024.tif"
)
RETRIEVED = "2026-01-31"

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
}
NOTES = [
    "This is historical observed water, not flood risk, a forecast or a probability of flooding.",
    "It does not separate floods from permanent or seasonal water.",
    "A percentage is a long-term average over months with valid satellite observations, "
    "not a share of years.",
    "Ice and cloud leave no valid observation, so floods can be missing.",
    "A value of 0 does not prove that the ground was never under water.",
    "Positions can be wrong by one 30 m cell or more, so the surrounding cells matter too.",
    "Landsat Collection 1 is used to 2021 and Collection 2 after that, with a position offset "
    "between them.",
]
NOT_RECORDED = (
    "Warning: this file is not the recorded JRC tile, so these values are not JRC results."
)
STATE_TEXT = {"no_water_recorded": "no water recorded", "no_data": "no data"}

# TIFF tag codes and field types used by the header tests.
NEW_SUBFILE, WIDTH, LENGTH, BITS, COMPRESSION, DESCRIPTION, FILL_ORDER = (
    254,
    256,
    257,
    258,
    259,
    270,
    266,
)
ORIENTATION, SAMPLES, PLANAR, SOFTWARE, PREDICTOR = 274, 277, 284, 305, 317
TILE_WIDTH, TILE_LENGTH, OFFSETS, COUNTS = 322, 323, 324, 325
SAMPLE_FORMAT, JPEG_TABLES, SCALE, TIEPOINT, TRANSFORM = 339, 347, 33550, 33922, 34264
GEOKEYS, NODATA = 34735, 42113
ASCII, SHORT, LONG, DOUBLE = 2, 3, 4, 12
FORMATS = {SHORT: "H", LONG: "I", DOUBLE: "d"}
GOOD_KEYS = {1024: 2, 1025: 1, 2048: 4326}


# --- Values and expected answers. ---


def pattern(rows, cols):
    """Invented values 0..100 and 255 that differ by row, by column and by tile."""
    values = (7 * rows + 13 * cols + 17 * (rows // TILE) + 29 * (cols // TILE)) % 103
    return np.where(values == 101, 255, np.where(values == 102, 0, values)).astype(np.uint8)


def constant(value):
    return lambda rows, cols: np.full(np.broadcast(rows, cols).shape, value, dtype=np.uint8)


def with_cells(base, cells):
    """`base` with single cells replaced: {(row, column): value}."""

    def values(rows, cols):
        rows, cols = np.broadcast_arrays(rows, cols)
        out = np.array(base(rows, cols))
        for (row, col), value in cells.items():
            out[(rows == row) & (cols == col)] = value
        return out

    return values


def cell_values(values, row, col):
    rows, cols = np.mgrid[row - 2 : row + 3, col - 3 : col + 4]
    return np.asarray(values(rows, cols))


def state(value):
    if value == 0:
        return "no_water_recorded"
    return "no_data" if value == 255 else "water_recorded"


def summary(values, row, col):
    window = cell_values(values, row, col)
    flat = [int(v) for v in window.ravel()]
    centre = int(window[2, 3])
    states = [state(v) for v in flat]
    water = [v for v in flat if 1 <= v <= 100]
    return (
        {"state": state(centre), "percent": centre if 1 <= centre <= 100 else None},
        {
            "rows": 5,
            "columns": 7,
            "cells": 35,
            "no_water_recorded": states.count("no_water_recorded"),
            "water_recorded": states.count("water_recorded"),
            "no_data": states.count("no_data"),
            "minimum_percent": min(water) if water else None,
            "maximum_percent": max(water) if water else None,
            "differs_from_centre": any(s != state(centre) for s in states),
        },
    )


def expected_json(values, row, col, sha256, retrieved_at=RETRIEVED):
    centre, window = summary(values, row, col)
    result = {
        "product": "historical_water_occurrence",
        "schema_version": 1,
        "source": {
            "dataset": "JRC Global Surface Water",
            "layer": "occurrence",
            "edition": "v1.5",
            "period": "March 1984 to December 2024",
            "url": SOURCE_URL,
            "sha256": sha256,
            "retrieved_at": retrieved_at,
            "is_recorded_tile": False,
        },
        "centre": centre,
        "window": window,
        "notes": NOTES,
        "attribution": "Source: EC JRC/Google",
        "citation": "Pekel et al. (2016), Nature 540, 418-422, doi:10.1038/nature20584",
    }
    return json.dumps(result, indent=2, ensure_ascii=True) + "\n"


def expected_text(values, row, col):
    centre, window = summary(values, row, col)
    shown = STATE_TEXT.get(centre["state"], f"water recorded {centre['percent']}%")
    if window["minimum_percent"] is None:
        lowest = "none"
    else:
        lowest = f"{window['minimum_percent']}% and {window['maximum_percent']}%"
    lines = [
        NOT_RECORDED,
        "Historical water occurrence around one place",
        "Dataset: JRC Global Surface Water v1.5, occurrence, March 1984 to December 2024",
        f"Cell containing the place: {shown}",
        "Surrounding window: 5 rows x 7 columns, 35 cells",
        f"  no water recorded: {window['no_water_recorded']}",
        f"  water recorded: {window['water_recorded']}",
        f"  no data: {window['no_data']}",
        f"Lowest and highest recorded occurrence: {lowest}",
        "Any cell in a different state from the cell containing the place: "
        + ("yes" if window["differs_from_centre"] else "no"),
        "Notes:",
        *(f"- {note}" for note in NOTES),
        "Source: EC JRC/Google",
        "Pekel et al. (2016), Nature 540, 418-422, doi:10.1038/nature20584",
    ]
    return "\n".join(lines) + "\n"


def decimal_text(scaled):
    """An integer number of 1e-30 units as a plain decimal."""
    sign, scaled = ("-" if scaled < 0 else ""), abs(scaled)
    whole, part = divmod(scaled, 10**30)
    return f"{sign}{whole}.{part:030d}"


def centre_of(row, col):
    """Longitude and latitude text of the middle of one cell (six decimals)."""
    lon = 20 * 10**6 + (2 * col + 1) * 125
    lat = 60 * 10**6 - (2 * row + 1) * 125
    return (
        f"{lon // 10**6}.{lon % 10**6:06d}",
        f"{lat // 10**6}.{lat % 10**6:06d}",
    )


# --- Writing files. ---


def block_of(row, col):
    return (row // TILE) * ACROSS + col // TILE


def blocks_for(centres):
    return sorted(
        {
            block_of(r, c)
            for row, col in centres
            for r in (row - 2, row + 2)
            for c in (col - 3, col + 3)
        }
    )


def raw_tile(values, index):
    top, left = (index // ACROSS) * TILE, (index % ACROSS) * TILE
    rows = np.arange(top, top + TILE)[:, None]
    cols = np.arange(left, left + TILE)[None, :]
    return np.asarray(values(rows, cols), dtype=np.uint8)


def stored(tile, predictor):
    """The bytes a tile has before compression."""
    if predictor == 2:
        tile = np.concatenate([tile[:, :1], np.diff(tile, axis=1)], axis=1)
    return tile.tobytes()


def write_tiff(path, blocks, default=GARBAGE, predictor=1, reduced=6):
    """A full-size file. `blocks` maps a tile index to its compressed bytes."""
    geo = [GOOD_KEYS[key] for key in (1024, 1025, 2048)]
    extratags = [
        (SCALE, "d", 3, (0.00025, 0.00025, 0.0), False),
        (TIEPOINT, "d", 6, (0.0, 0.0, 0.0, 20.0, 60.0, 0.0), False),
        (GEOKEYS, "H", 16, (1, 1, 0, 3, 1024, 0, 1, geo[0], 1025, 0, 1, geo[1], 2048, 0, 1, geo[2]),
         False),
    ]  # fmt: skip
    with tifffile.TiffWriter(path, bigtiff=False) as out:
        out.write(
            (blocks.get(i, default) for i in range(BLOCKS)),
            shape=(SIDE, SIDE),
            dtype="uint8",
            tile=(TILE, TILE),
            compression=8,
            predictor=predictor if predictor != 1 else None,
            photometric="minisblack",
            extratags=extratags,
            metadata=None,
            software=False,
        )
        for _ in range(reduced):
            out.write(
                np.zeros((16, 16), np.uint8),
                subfiletype=1,
                photometric="minisblack",
                metadata=None,
                software=False,
            )
    return path


def ifd_offsets(data):
    offsets, at = [], struct.unpack_from("<I", data, 4)[0]
    while at and at not in offsets:
        offsets.append(at)
        count = struct.unpack_from("<H", data, at)[0]
        at = struct.unpack_from("<I", data, at + 2 + 12 * count)[0]
    return offsets


def entries(data, at):
    """[(code, the 12 bytes of the entry)] and the offset of the next directory."""
    count = struct.unpack_from("<H", data, at)[0]
    found = [bytes(data[at + 2 + 12 * i : at + 14 + 12 * i]) for i in range(count)]
    return (
        [(struct.unpack_from("<H", e)[0], e) for e in found],
        struct.unpack_from("<I", data, at + 2 + 12 * count)[0],
    )


def append(data, payload):
    if len(data) % 2:
        data += b"\0"
    at = len(data)
    data += payload
    return at


def payload_of(kind, values):
    if isinstance(values, bytes):
        return values, len(values) // struct.calcsize(FORMATS.get(kind, "B"))
    return struct.pack(f"<{len(values)}{FORMATS[kind]}", *values), len(values)


def entry(data, code, kind, values):
    payload, count = payload_of(kind, values)
    if len(payload) <= 4:
        value = payload.ljust(4, b"\0")
    else:
        value = struct.pack("<I", append(data, payload))
    return struct.pack("<HHI", code, kind, count) + value


def edit_page(data, page=0, put=(), drop=(), repeat=None):
    """A copy of a file with one directory changed.

    put: [(code, field type, values)] replaces or adds tags. drop: codes to remove.
    repeat: (code, field type, values, times) adds the same tag many times.
    """
    data = bytearray(data)
    chain = ifd_offsets(data)
    found, after = entries(data, chain[page])
    replaced = {code for code, _, _ in put} | set(drop)
    kept = [(code, e) for code, e in found if code not in replaced]
    kept += [(code, entry(data, code, kind, values)) for code, kind, values in put]
    if repeat:
        code, kind, values, times = repeat
        one = entry(data, code, kind, values)
        kept += [(code, one)] * times
    kept.sort(key=lambda item: item[0])
    body = struct.pack("<H", len(kept)) + b"".join(e for _, e in kept) + struct.pack("<I", after)
    at = append(data, body)
    if page == 0:
        struct.pack_into("<I", data, 4, at)
    else:
        before = chain[page - 1]
        count = struct.unpack_from("<H", data, before)[0]
        struct.pack_into("<I", data, before + 2 + 12 * count, at)
    return bytes(data)


def next_field(data, at):
    return at + 2 + 12 * struct.unpack_from("<H", data, at)[0]


def longer_chain(data, extra):
    """Append `extra` more reduced pages, each a copy of the last directory."""
    data = bytearray(data)
    last = ifd_offsets(data)[-1]
    body = bytes(data[last : next_field(data, last)])
    for _ in range(extra):
        at = append(data, body + bytes(4))
        struct.pack_into("<I", data, next_field(data, last), at)
        last = at
    return bytes(data)


def circular_chain(data):
    data = bytearray(data)
    chain = ifd_offsets(data)
    struct.pack_into("<I", data, next_field(data, chain[-1]), chain[1])
    return bytes(data)


def geokeys(keys):
    flat = [1, 1, 0, len(keys)]
    for key, value in sorted(keys.items()):
        flat += [key, 0, 1, value]
    return (GEOKEYS, SHORT, flat)


def block_table(data):
    with_tags = dict(entries(data, ifd_offsets(data)[0])[0])
    tables = []
    for code in (OFFSETS, COUNTS):
        _, kind, count, at = struct.unpack("<HHII", with_tags[code])
        tables.append(list(struct.unpack_from(f"<{count}{FORMATS[kind]}", data, at)))
    return tables


def set_block(data, index, offset=None, count=None):
    offsets, counts = block_table(data)
    if offset is not None:
        offsets[index] = offset
    if count is not None:
        counts[index] = count
    return edit_page(data, put=[(OFFSETS, LONG, offsets), (COUNTS, LONG, counts)])


# --- Running the program. ---


def text_of(raw):
    return raw.decode("utf-8").replace("\r\n", "\n")


def run(*arguments, cwd=None, command=("water-history",)):
    done = subprocess.run(
        [sys.executable, "-m", "eestifloodrisk", *command, *arguments],
        capture_output=True,
        cwd=cwd,
        timeout=60,
    )
    return SimpleNamespace(code=done.returncode, out=text_of(done.stdout), err=text_of(done.stderr))


def arguments_for(manifest, lon, lat, form="json"):
    return ["--lon", lon, "--lat", lat, "--manifest", str(manifest), "--format", form]


def require_pinned_tifffile():
    """A1.4: the metadata limit cases hold for this version of tifffile and no other."""
    assert metadata.version("tifffile") == "2026.12.12"


def ask(manifest, lon, lat, form="json", cwd=None):
    return run(*arguments_for(manifest, lon, lat, form), cwd=cwd)


def refused(done, code):
    line = f"Cannot give a result. [{code}] {MESSAGES[code]}\n"
    assert (done.code, done.out, done.err) == (2, "", line)


def answered(done, expected):
    assert (done.code, done.err) == (0, "")
    assert done.out == expected


def parallel(function, items):
    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(function, items))


# The child watches the program from inside and writes what it saw to a JSON file. It replaces
# only os.lstat, os.fstat, os.open and open, and never changes what system the program sees.
CHILD = r"""
import builtins, io, json, os, stat, sys

config = json.loads(sys.argv[1])
report = {"opens": [], "writes": [], "touched": [], "peak": None}
watched, deny_open, deny_lstat = config["watch"], config["deny"], config["deny_lstat"]
irregular, irregular_handles = config["not_regular"], set()


def named(value):
    try:
        value = os.fspath(value)
    except TypeError:
        return None
    return value.decode("utf-8", "replace") if isinstance(value, bytes) else value


def recorder(function, kind, denied):
    def wrapper(path, *args, **kwargs):
        name = named(path)
        if name is not None:
            network = name.replace(chr(92), "/").startswith("//")
            if network or (watched and watched in name):
                report["touched"].append(kind)
            if network:  # never passed on: no test or mutant can reach a server
                raise OSError("a network path is not reached from a test")
            if name in denied:
                raise PermissionError(13, "denied for this test", name)
        result = function(path, *args, **kwargs)
        if kind == "open" and name is not None:
            handle = result if isinstance(result, int) else result.fileno()
            (irregular_handles.add if name in irregular else irregular_handles.discard)(handle)
        return result

    return wrapper


_real_open, _real_fstat = io.open, os.fstat


def fstat(handle):
    found = _real_fstat(handle)
    if handle in irregular_handles:
        return os.stat_result((stat.S_IFCHR | 0o600, *found[1:10]))
    return found


builtins.open = io.open = recorder(io.open, "open", deny_open)
os.open = recorder(os.open, "open", deny_open)
os.lstat = recorder(os.lstat, "lstat", deny_lstat)
os.fstat = fstat

tmp = config["folder"]


def audit(event, args):
    if event != "open" or not isinstance(args[0], (str, bytes)):
        return
    name = named(args[0])
    mode, flags = args[1], args[2]
    writing = any(c in mode for c in "wax+") if mode else bool(flags & (os.O_WRONLY | os.O_RDWR))
    if name == config["report"]:
        return
    if writing and "__pycache__" not in name:
        report["writes"].append(name)
    if name.startswith(tmp + "/") or name.startswith(tmp + chr(92)) or not os.path.isabs(name):
        report["opens"].append(name)


sys.addaudithook(audit)
import runpy

code = 0
sys.argv = ["eestifloodrisk", *config["arguments"]]
try:
    runpy.run_module("eestifloodrisk", run_name="__main__", alter_sys=True)
except SystemExit as stop:
    code = stop.code
except BaseException:
    import traceback

    traceback.print_exc()
    code = 1
report["modules"] = sorted(sys.modules)
if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
            (name, ctypes.c_size_t) for name in ("peak", "b", "c", "d", "e", "f", "g", "h")
        ]

    kernel = ctypes.WinDLL("kernel32")
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    query = kernel.K32GetProcessMemoryInfo
    query.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    counters = Counters(cb=ctypes.sizeof(Counters))
    if query(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
        report["peak"] = counters.peak
sys.stdout.flush()
with _real_open(config["report"], "w", encoding="utf-8") as out:
    json.dump(report, out)
sys.exit(code)
"""

# A small process between pytest and the child: on Linux a child's peak starts at its parent's.
LAUNCHER = r"""
import json, subprocess, sys

code = subprocess.run([sys.executable, "-c", sys.argv[1], sys.argv[2]]).returncode
if sys.platform != "win32":
    import resource

    path = json.loads(sys.argv[2])["report"]
    with open(path, encoding="utf-8") as report_file:
        report = json.load(report_file)
    report["peak"] = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss * 1024
    with open(path, "w", encoding="utf-8") as report_file:
        json.dump(report, report_file)
sys.exit(code)
"""


def watch(arguments, folder, watched=MARK, deny=(), deny_lstat=(), not_regular=(), timeout=90):
    """Run the program in an instrumented process. `arguments` includes the subcommand."""
    report = folder.parent / f"{folder.name}-report.json"
    report.unlink(missing_ok=True)
    config = {
        "arguments": [str(a) for a in arguments],
        "folder": str(folder),
        "watch": watched,
        "deny": [str(p) for p in deny],
        "deny_lstat": [str(p) for p in deny_lstat],
        "not_regular": [str(p) for p in not_regular],
        "report": str(report),
    }
    done = subprocess.run(
        [sys.executable, "-c", LAUNCHER, CHILD, json.dumps(config)],
        capture_output=True,
        cwd=folder,
        timeout=timeout,
    )
    assert report.exists(), text_of(done.stderr)
    seen = json.loads(report.read_text(encoding="utf-8"))
    return SimpleNamespace(
        code=done.returncode, out=text_of(done.stdout), err=text_of(done.stderr), **seen
    )


# --- Fixtures. ---


class Place:
    """One temporary folder with synthetic files and their manifests."""

    def __init__(self, folder):
        self.folder = folder
        self.count = 0

    def path(self, name=None):
        self.count += 1
        return self.folder / (name or f"{MARK}-{self.count}.tif.sealed")

    def save(self, data, name=None):
        path = self.path(name)
        path.write_bytes(data)
        return path

    def tile(self, values=pattern, centres=((5000, 15000),), predictor=1, **kwargs):
        blocks = {
            i: zlib.compress(stored(raw_tile(values, i), predictor), 1) for i in blocks_for(centres)
        }
        return write_tiff(self.path(), blocks, predictor=predictor, **kwargs)

    def fields(self, tile):
        data = tile.read_bytes()
        return {
            "manifest_version": 1,
            "path": str(tile),
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "source_url": SOURCE_URL,
            "edition": "v1.5",
            "retrieved_at": RETRIEVED,
        }

    def manifest(self, tile=None, drop=(), raw=None, **changes):
        if raw is None:
            fields = {**(self.fields(tile) if tile else {}), **changes}
            for name in drop:
                del fields[name]
            raw = json.dumps(fields).encode("utf-8")
        return self.save(raw, f"{MARK}-{self.count}-manifest.json")


@pytest.fixture
def place(tmp_path):
    folder = tmp_path / MARK
    folder.mkdir()
    return Place(folder)


@pytest.fixture(scope="session")
def good(tmp_path_factory):
    """One good file with the pattern around cell (5000, 15000), and its bytes."""
    folder = tmp_path_factory.mktemp("good")
    shared = Place(folder)
    path = shared.tile()
    lon, lat = centre_of(5000, 15000)
    return SimpleNamespace(path=path, data=path.read_bytes(), row=5000, col=15000, lon=lon, lat=lat)


@pytest.fixture(scope="session")
def kit():
    """Everything above, for the test files (which cannot import this module)."""
    names = {k: v for k, v in globals().items() if not k.startswith("__")}
    return SimpleNamespace(**names)
