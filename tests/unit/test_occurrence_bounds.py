"""EF-027 amendment A3: memory before allocation, and output that cannot be written.

Synthetic files only. The two large-memory cases need about 500 MiB on a build without the fix, so
such a build is run on a cloud Linux machine only.
"""

import hashlib
import os
import struct
import subprocess
import sys
from types import SimpleNamespace

import pytest

ROW, COL = 7_000, 9_000
MIB = 1024 * 1024
OUTPUT_LINE = "Cannot give a result. [OUTPUT] The answer could not be written.\n"
LINUX = pytest.mark.skipif(sys.platform != "linux", reason="needs a Linux device or limit")

# Sets up the two streams from inside. On Windows no descriptor is closed: NumPy stops the process
# while it loads if one is (amendment A4, probe record P2).
SETUP = r"""
import os, sys

for number, name, how in ((1, "stdout", sys.argv[1]), (2, "stderr", sys.argv[2])):
    if how == "missing":
        if sys.platform != "win32":
            os.close(number)
        setattr(sys, name, None)
        setattr(sys, "__" + name + "__", None)
    elif how == "closed":  # closed after start: the stream object is still there
        if sys.platform == "win32":  # every write fails on a descriptor opened for reading
            spare = os.open(os.devnull, os.O_RDONLY)
            os.dup2(spare, number)
            os.close(spare)
        else:
            os.close(number)
"""

# Then runs the program as `python -m` would.
STREAMS = (
    SETUP
    + r"""
import runpy

sys.argv = ["eestifloodrisk", *sys.argv[3:]]
runpy.run_module("eestifloodrisk", run_name="__main__", alter_sys=True)
"""
)

# Or, for the controls, a program without the product: it loads NumPy, as the product later does,
# and tells the other stream what became of the one that was set up.
TRIVIAL = (
    SETUP
    + r"""
import numpy

number, name, other = (1, "stdout", "stderr") if sys.argv[1] != "pipe" else (2, "stderr", "stdout")
state = "no stream"
if getattr(sys, name) is not None:
    try:
        os.write(number, b"x")
        state = "written"
    except OSError:
        state = "write fails"
getattr(sys, other).write(state + "\n")
"""
)


def emit(
    arguments, out="pipe", err="pipe", unbuffered=False, folder=None, limit=None, program=STREAMS
):
    """out, err: pipe, file, full, gone (a pipe nobody reads), missing (as when the program is
    started without it) or closed (its descriptor is closed after start)."""
    handles, streams = [], {}
    for name, how in (("stdout", out), ("stderr", err)):
        if how == "gone":
            reading, writing = os.pipe()
            os.close(reading)
            handles.append(writing)
            streams[name] = writing
        elif how in ("full", "file"):
            path = "/dev/" + "full" if how == "full" else folder / f"{name}.txt"
            handles.append(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600))
            streams[name] = handles[-1]
        else:
            streams[name] = subprocess.PIPE
    environment = {k: v for k, v in os.environ.items() if k != "PYTHONUNBUFFERED"}
    command = [sys.executable, *(["-u"] if unbuffered else []), "-c", program, out, err]
    options = {}
    if limit is not None:
        import resource

        options["preexec_fn"] = lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))
    try:
        done = subprocess.run(
            [*command, "water-history", *arguments],
            env=environment,
            timeout=60,
            check=False,
            **streams,
            **options,
        )
    finally:
        for handle in handles:
            os.close(handle)
    text = {
        name: (value or b"").decode("utf-8").replace("\r\n", "\n")
        for name, value in (("out", done.stdout), ("err", done.stderr))
    }
    return SimpleNamespace(code=done.returncode, **text)


@pytest.fixture
def good(kit, place):
    """A valid synthetic tile, its arguments and both expected answers."""
    tile = place.tile(centres=[(ROW, COL)])
    manifest = place.manifest(tile)
    digest = place.fields(tile)["sha256"]
    return SimpleNamespace(
        tile=tile,
        arguments=lambda form: kit.arguments_for(manifest, *kit.centre_of(ROW, COL), form),
        expected={
            "json": kit.expected_json(kit.pattern, ROW, COL, digest),
            "text": kit.expected_text(kit.pattern, ROW, COL),
        },
    )


def ask_about(kit, place, data):
    manifest = place.manifest(place.save(data))
    return kit.ask(manifest, *kit.centre_of(ROW, COL))


def assert_right_answer(kit, place, data):
    digest = hashlib.sha256(data).hexdigest()
    kit.answered(ask_about(kit, place, data), kit.expected_json(kit.pattern, ROW, COL, digest))


# --- Format marks (A3.2). ---

LSM_INFO = struct.pack("<II", 0x0400494C, 512) + bytes(504)
NDPI = [(271, 2, b"Hamamatsu\0"), (65420, 4, [1])]
MARKS = {
    "scanimage-software": [(305, 2, b"SI.LINE_FORMAT\0")],
    "scanimage-description": [(270, 2, b"state.software=3\0")],
    "lsm": [(34412, 1, LSM_INFO)],
    "ndpi": NDPI,
    "ndpi-capture-mode": [*NDPI, (65441, 4, [6])],
}


@pytest.mark.parametrize("mark", list(MARKS))
def test_a_valid_file_with_a_format_mark_is_answered(kit, place, good, mark):
    assert_right_answer(kit, place, kit.edit_page(good.tile.read_bytes(), put=MARKS[mark]))


def test_a_format_mark_does_not_decide_the_refusal(kit, place, good):
    bad_keys = kit.geokeys({1024: 2, 1025: 1, 2048: 4180})
    data = kit.edit_page(good.tile.read_bytes(), put=[*MARKS["lsm"], bad_keys])
    kit.refused(ask_about(kit, place, data), "CRS")


# --- The GeoKey count (A3.3). ---

KEYS = [1024, 0, 1, 2, 1025, 0, 1, 1, 2048, 0, 1, 4326]
SPARE = [3072, 0, 1, 7]


def with_directory(kit, data, numbers, kind=None):
    return kit.edit_page(data, put=[(kit.GEOKEYS, kind or kit.SHORT, numbers)])


@pytest.mark.parametrize(
    "numbers",
    [
        [1, 1, 0, 3, *KEYS],
        [1, 1, 0, 4, *KEYS, *SPARE],
        [1, 1, 0, 3, *KEYS, *SPARE],
        [1, 1, 0, 3, *KEYS, 1024, 0, 1, 7],
    ],
    ids=["exact-3", "exact-4", "longer", "second-1024-after-the-count"],
)
def test_a_directory_long_enough_for_its_count_is_accepted(kit, place, good, numbers):
    assert_right_answer(kit, place, with_directory(kit, good.tile.read_bytes(), numbers))


@pytest.mark.parametrize(
    "numbers",
    [
        [1, 1, 0, 4, *KEYS],
        [1, 1, 0, 4, *KEYS, 3072, 0, 1],
        [1, 1, 0, 65535, *KEYS],
    ],
    ids=["one-too-high", "one-number-short", "far-too-high"],
)
def test_a_count_beyond_the_directory_is_refused(kit, place, good, numbers):
    data = with_directory(kit, good.tile.read_bytes(), numbers)
    kit.refused(ask_about(kit, place, data), "CRS")


def watched(kit, place, data):
    manifest = place.manifest(place.save(data))
    arguments = ["water-history", *kit.arguments_for(manifest, *kit.centre_of(ROW, COL))]
    return kit.watch(arguments, place.folder, timeout=60)


def test_a_very_high_key_count_uses_no_memory(kit, place, good):
    kit.require_pinned_tifffile()
    numbers = [1, 1, 0, 60_000_000, *KEYS]
    seen = watched(kit, place, with_directory(kit, good.tile.read_bytes(), numbers, kit.LONG))
    assert seen.peak is not None and seen.peak <= 384 * MIB
    kit.refused(seen, "CRS")


# --- A file that tifffile's ScanImage branch would fill memory with (A3.2). ---


def scanimage_file(size, stride, strips, mark=(270, b"state.x=1\0")):
    """A marked 1 x `strips` image, four reduced pages at equal distances, then nothing."""

    def u(value):
        return struct.pack("<I", value)

    def entry(code, kind, count, value):
        return struct.pack("<HHI4s", code, kind, count, value)

    text_at = 8 + 2 + 12 * 7 + 4
    offsets_at = text_at + len(mark[1]) + len(mark[1]) % 2
    counts_at = offsets_at + 4 * strips
    pixels_at = counts_at + 4 * strips
    first = pixels_at + strips + strips % 2
    pages = [first + i * stride for i in range(4)]

    def image(offsets):
        return [
            entry(256, 4, 1, u(1)),
            entry(257, 4, 1, u(strips)),
            entry(258, 4, 1, u(8)),
            entry(273, 4, strips, u(offsets)),
            entry(278, 4, 1, u(1)),
            entry(279, 4, strips, u(counts_at)),
        ]

    def directory(entries, after):
        ordered = sorted(entries, key=lambda e: struct.unpack_from("<H", e)[0])
        return struct.pack("<H", len(ordered)) + b"".join(ordered) + u(after)

    marked = entry(mark[0], 2, len(mark[1]), u(text_at))
    data = bytearray(b"II*\0" + u(8))
    data += directory([*image(offsets_at), marked], pages[0]) + mark[1] + bytes(len(mark[1]) % 2)
    data += struct.pack(f"<{strips}I", *range(pixels_at, pixels_at + strips))
    data += struct.pack(f"<{strips}I", *[1] * strips) + bytes(first - pixels_at)
    for i, at in enumerate(pages):
        near = at + 90  # its pixels, then its own strip list
        own = near + strips + strips % 2
        after = pages[i + 1] if i < 3 else 0
        page = directory([entry(254, 4, 1, u(1)), *image(own)], after)
        page += bytes(strips + strips % 2)
        page += struct.pack(f"<{strips}I", *range(near, near + strips))
        data += page + bytes(stride - len(page))
    data += bytes(size - len(data))
    return bytes(data)


def test_a_scanimage_mark_uses_no_memory(kit, place):
    kit.require_pinned_tifffile()
    seen = watched(kit, place, scanimage_file(64 * MIB, stride=410, strips=64))
    assert seen.peak is not None and seen.peak <= 384 * MIB
    kit.refused(seen, "IMAGE")


# --- Output that cannot be written (A3.4). ---


@pytest.mark.parametrize("form", ["text", "json"])
@pytest.mark.parametrize("out", ["pipe", "file"])
def test_a_written_answer_has_exit_code_0(place, good, out, form):
    done = emit(good.arguments(form), out=out, folder=place.folder)
    if out == "file":
        done.out = (place.folder / "stdout.txt").read_bytes().decode().replace("\r\n", "\n")
    assert (done.code, done.out, done.err) == (0, good.expected[form], "")


@pytest.mark.parametrize("form", ["text", "json"])
@pytest.mark.parametrize("out", ["missing", "closed", "gone", pytest.param("full", marks=LINUX)])
@pytest.mark.parametrize("unbuffered", [False, True], ids=["buffered", "unbuffered"])
def test_an_answer_that_cannot_be_written(good, out, form, unbuffered):
    done = emit(good.arguments(form), out=out, unbuffered=unbuffered)
    assert (done.code, done.out, done.err) == (2, "", OUTPUT_LINE)


@LINUX
@pytest.mark.parametrize("unbuffered", [False, True], ids=["buffered", "unbuffered"])
def test_an_answer_that_is_only_partly_written(place, good, unbuffered):
    done = emit(
        good.arguments("json"), out="file", folder=place.folder, unbuffered=unbuffered, limit=100
    )
    assert (done.code, done.err) == (2, OUTPUT_LINE)
    assert (place.folder / "stdout.txt").stat().st_size <= 100


NO_STDERR = ["missing", "closed", "gone", pytest.param("full", marks=LINUX)]


@pytest.mark.parametrize("err", NO_STDERR)
@pytest.mark.parametrize(
    "arguments",
    [
        ["--lon", "abc", "--lat", "58", "--manifest", "m.json"],
        ["--no-such-option"],
    ],
    ids=["refusal", "usage"],
)
def test_a_refusal_without_stderr(arguments, err):
    done = emit(arguments, err=err)
    assert (done.code, done.out) == (2, "")


@pytest.mark.parametrize("err", NO_STDERR)
@pytest.mark.parametrize("out", ["missing", "gone"])
def test_output_failure_without_stderr(good, out, err):
    done = emit(good.arguments("json"), out=out, err=err)
    assert (done.code, done.out) == (2, "")


@pytest.mark.parametrize("err", ["missing", "closed", "gone"])
def test_an_answer_does_not_need_stderr(good, err):
    done = emit(good.arguments("json"), err=err)
    assert (done.code, done.out) == (0, good.expected["json"])


@pytest.mark.parametrize("how", ["missing", "closed"])
@pytest.mark.parametrize("name", ["stdout", "stderr"])
def test_the_stream_setup_without_the_product(name, how):
    setup = {"out" if name == "stdout" else "err": how}
    done = emit([], program=TRIVIAL, **setup)
    state = "no stream\n" if how == "missing" else "write fails\n"
    expected = (0, "", state) if name == "stdout" else (0, state, "")
    assert (done.code, done.out, done.err) == expected
