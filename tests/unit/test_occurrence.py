"""Historical water at a point: paths, manifest, file checks, header checks and damaged files.

All files are synthetic (tests/conftest.py).
"""

import json
import math
import os
import struct
import zlib
from functools import cache

import pytest

B = chr(92)
MARK = "zzmarkzz"
LEX = "qqlexicalqq"  # only in refused texts, so a recorded call on one is certain
WINDOWS = os.name == "nt"

# --- 5.1 Path rule, checked on the text before any file-system call. ---
# Rules 1 to 4 are the same on every system (amendment A1.2).

UNC_BACKWARD = B * 2 + "server" + B + "share" + B + "m.json"
UNC_FORWARD = "//server/share/t.tif"

# (name, text, the part of it that a recorded call would carry)
LEXICAL = [
    ("unc", UNC_BACKWARD, "server"),
    ("unc-forward", UNC_FORWARD, "server"),
    ("unc-back-forward", B + "/" + LEX, LEX),
    ("unc-forward-back", "/" + B + LEX, LEX),
    ("long-path-prefix", B * 2 + "?" + B + LEX, LEX),
    ("device", B * 2 + "." + B + LEX, LEX),
    ("url", "https:" + "//" + LEX + "/m", LEX),
    ("url-backward", "https:" + B * 2 + LEX, LEX),
    ("vsicurl", "/vsicurl/" + LEX, LEX),
    ("vsimem", "/vsimem/" + LEX, LEX),
    ("vsimem-backward", B + "vsimem" + B + LEX, LEX),
    ("stream", LEX + ".json:stream", LEX),
    ("drive-relative", "C:" + LEX, LEX),
    ("url-like", "file:" + LEX, LEX),
    ("colon-inside", "folder/a:" + LEX, LEX),
    ("colon-after-digit", "1:/" + LEX, LEX),
    ("second-colon", "C:" + "/a:" + LEX, LEX),
    ("control", LEX + chr(1), LEX),
    ("newline", LEX + "\nsecond", LEX),
    ("delete", LEX + chr(127), LEX),
    ("too-long", LEX + "a" * (1025 - len(LEX)), LEX),
]
LEXICAL_PARAMS = [pytest.param(text, needle, id=name) for name, text, needle in LEXICAL]


def manifest_naming(kit, place, path):
    """A manifest, correct except that nothing was measured, whose tile path is `path`."""
    fields = dict(
        manifest_version=1,
        path=path,
        bytes=10,
        sha256="0" * 64,
        source_url=kit.SOURCE_URL,
        edition="v1.5",
        retrieved_at=kit.RETRIEVED,
    )
    manifest = place.folder / "plain.json"
    manifest.write_bytes(json.dumps(fields).encode("utf-8"))
    return manifest.name


def watched_run(kit, place, manifest, **kwargs):
    arguments = ["water-history", *kit.arguments_for(manifest, "25.000125", "58.000125")]
    return kit.watch(arguments, place.folder, **kwargs)


@pytest.mark.parametrize(("text", "needle"), LEXICAL_PARAMS)
def test_manifest_argument_is_refused_before_any_file_system_call(kit, place, text, needle):
    seen = watched_run(kit, place, text, watched=needle)
    kit.refused(seen, "MANIFEST_PATH")
    assert seen.touched == []


@pytest.mark.parametrize(("text", "needle"), LEXICAL_PARAMS)
def test_tile_path_field_is_refused_before_any_file_system_call(kit, place, text, needle):
    seen = watched_run(kit, place, manifest_naming(kit, place, text), watched=needle)
    kit.refused(seen, "TILE_PATH")
    assert seen.touched == []


def test_the_recorder_sees_lstat_of_a_path_that_passes_the_text_rule(kit, place):
    missing = f"{LEX}-missing.json"
    seen = watched_run(kit, place, missing, watched=missing)
    kit.refused(seen, "MANIFEST_PATH")
    assert "lstat" in seen.touched


def test_the_recorder_sees_lstat_of_the_tile(kit, place):
    missing = str(place.folder / f"{LEX}-missing.tif.sealed")
    seen = watched_run(kit, place, manifest_naming(kit, place, missing), watched=LEX)
    kit.refused(seen, "TILE_PATH")
    assert "lstat" in seen.touched


@pytest.mark.parametrize(
    "path",
    [
        pytest.param(MARK + "/tile.tif.sealed", id="relative"),
        pytest.param("", id="empty"),
        pytest.param("/" + MARK + chr(0), id="nul"),
        pytest.param("/" + MARK + chr(0xD800), id="lone-surrogate"),
    ],
)
def test_bad_tile_path_text(kit, place, good, path):
    manifest = place.manifest(good.path, path=path)
    kit.refused(kit.ask(manifest, good.lon, good.lat, cwd=place.folder), "TILE_PATH")


def test_empty_manifest_argument(kit, good):
    kit.refused(kit.ask("", good.lon, good.lat), "MANIFEST_PATH")


# Rule 5 depends on the real system. The Windows cases must run in every Windows CI job.
ON_WINDOWS = pytest.mark.skipif(not WINDOWS, reason="rule 5 for Windows needs real Windows")
OFF_WINDOWS = pytest.mark.skipif(WINDOWS, reason="rule 5 off Windows")


@ON_WINDOWS
@pytest.mark.parametrize("text", [B + "t.tif", "/t.tif"], ids=["backward", "forward"])
def test_windows_rooted_path_without_a_drive_is_refused(kit, place, text):
    seen = watched_run(kit, place, manifest_naming(kit, place, text), watched="t.tif")
    kit.refused(seen, "TILE_PATH")
    assert seen.touched == []


@ON_WINDOWS
@pytest.mark.parametrize("separator", [B, "/"], ids=["backward", "forward"])
def test_windows_existing_tile_without_its_drive_letter_is_refused(kit, place, good, separator):
    assert str(good.path)[1] == ":"
    rooted = str(good.path)[2:].replace(B, separator)
    manifest = place.manifest(good.path, path=rooted)
    kit.refused(kit.ask(manifest, good.lon, good.lat), "TILE_PATH")


@ON_WINDOWS
@pytest.mark.parametrize("separator", [B, "/"], ids=["backward", "forward"])
def test_windows_drive_path_is_accepted(kit, place, good, separator):
    assert str(good.path)[1] == ":"
    manifest = place.manifest(good.path, path=str(good.path).replace(B, separator))
    done = kit.ask(manifest, good.lon, good.lat)
    assert (done.code, done.err) == (0, "")


@OFF_WINDOWS
@pytest.mark.parametrize(
    "text",
    ["C:" + B + "t.tif", "C:" + "/t.tif", B + "t.tif"],
    ids=["drive-backward", "drive-forward", "rooted-backward"],
)
def test_only_a_leading_slash_is_absolute_off_windows(kit, place, text):
    seen = watched_run(kit, place, manifest_naming(kit, place, text), watched="t.tif")
    kit.refused(seen, "TILE_PATH")
    assert seen.touched == []


@OFF_WINDOWS
def test_colon_after_one_letter_passes_the_text_rule(kit, place, good):
    (place.folder / "C:").mkdir()
    place.manifest(good.path).rename(place.folder / "C:" / "m.json")
    done = kit.ask("C:" + "/m.json", good.lon, good.lat, cwd=place.folder)
    assert (done.code, done.err) == (0, "")


@OFF_WINDOWS
def test_other_colon_is_refused_even_if_the_file_exists(kit, place, good):
    manifest = place.manifest(good.path).rename(place.folder / "a:b.json")
    kit.refused(kit.ask(manifest.name, good.lon, good.lat, cwd=place.folder), "MANIFEST_PATH")


def test_relative_manifest_argument_is_accepted(kit, place, good):
    manifest = place.manifest(good.path)
    done = kit.ask(manifest.name, good.lon, good.lat, cwd=place.folder)
    assert (done.code, done.err) == (0, "")


def not_a_regular_file(kit, place, good, kind):
    target = place.folder / f"{MARK}-{kind}"
    if kind == "folder":
        target.mkdir()
    elif kind == "link-to-tile":
        target.symlink_to(good.path)
    elif kind == "link-to-manifest":
        target.symlink_to(place.manifest(good.path))
    elif kind == "fifo":
        os.mkfifo(target)
    return target


FIFO = pytest.param("fifo", marks=pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no FIFO"))


@pytest.mark.parametrize("kind", ["missing", "folder", "link-to-manifest", FIFO])
def test_manifest_must_be_a_regular_file(kit, place, good, kind):
    target = not_a_regular_file(kit, place, good, kind)
    kit.refused(kit.ask(target, good.lon, good.lat), "MANIFEST_PATH")


@pytest.mark.parametrize("kind", ["missing", "folder", "link-to-tile", FIFO])
def test_tile_must_be_a_regular_file(kit, place, good, kind):
    target = not_a_regular_file(kit, place, good, kind)
    manifest = place.manifest(good.path, path=str(target))
    kit.refused(kit.ask(manifest, good.lon, good.lat), "TILE_PATH")


# --- 5.2 Manifest. ---


def test_manifest_that_cannot_be_opened(kit, place, good):
    manifest = place.manifest(good.path)
    arguments = ["water-history", *kit.arguments_for(manifest, good.lon, good.lat)]
    kit.refused(kit.watch(arguments, place.folder, deny=[manifest]), "MANIFEST_READ")


def test_tile_that_cannot_be_opened(kit, place, good):
    manifest = place.manifest(good.path)
    arguments = ["water-history", *kit.arguments_for(manifest, good.lon, good.lat)]
    kit.refused(kit.watch(arguments, place.folder, deny=[good.path]), "TILE_READ")


@pytest.mark.parametrize("which", ["manifest", "tile"])
@pytest.mark.parametrize("failure", ["deny_lstat", "not_regular"], ids=["lstat", "fstat"])
def test_a_failed_lstat_or_an_irregular_handle_is_a_path_error(kit, place, good, which, failure):
    manifest = place.manifest(good.path)
    target = manifest if which == "manifest" else good.path
    arguments = ["water-history", *kit.arguments_for(manifest, good.lon, good.lat)]
    seen = kit.watch(arguments, place.folder, **{failure: [target]})
    kit.refused(seen, f"{which.upper()}_PATH")


@pytest.mark.parametrize(("size", "accepted"), [(16_384, True), (16_385, False), (100_000, False)])
def test_manifest_size_limit(kit, place, good, size, accepted):
    raw = json.dumps(place.fields(good.path)).encode("utf-8")
    manifest = place.manifest(raw=raw + b" " * (size - len(raw)))
    done = kit.ask(manifest, good.lon, good.lat)
    if accepted:
        assert (done.code, done.err) == (0, "")
    else:
        kit.refused(done, "MANIFEST_READ")


CHANGES = {
    "version-true": {"manifest_version": True},
    "version-float": {"manifest_version": 1.0},
    "version-2": {"manifest_version": 2},
    "version-text": {"manifest_version": "1"},
    "path-number": {"path": 5},
    "path-null": {"path": None},
    "bytes-true": {"bytes": True},
    "bytes-zero": {"bytes": 0},
    "bytes-negative": {"bytes": -1},
    "bytes-over": {"bytes": 67_108_865},
    "bytes-float": {"bytes": 100.0},
    "bytes-text": {"bytes": "100"},
    "sha-short": {"sha256": "a" * 63},
    "sha-long": {"sha256": "a" * 65},
    "sha-not-hex": {"sha256": "g" * 64},
    "sha-newline": {"sha256": "a" * 64 + "\n"},
    "sha-number": {"sha256": 1},
    "url": {"source_url": "https:" + "//example.org/" + MARK},
    "edition": {"edition": "v1.4"},
    "date-impossible": {"retrieved_at": "2026-02-30"},
    "date-short": {"retrieved_at": "2026-1-31"},
    "date-basic": {"retrieved_at": "20260131"},
    "date-time": {"retrieved_at": "2026-01-31T00:00:00"},
    "date-space": {"retrieved_at": " 2026-01-31"},
    "date-newline": {"retrieved_at": "2026-01-31\n"},
    "date-other-digits": {"retrieved_at": "".join(chr(0x660 + int(c)) for c in "2026") + "-01-31"},
    "date-number": {"retrieved_at": 20260131},
    "extra": {MARK: 1},
}
FIELDS = [
    "manifest_version",
    "path",
    "bytes",
    "sha256",
    "source_url",
    "edition",
    "retrieved_at",
]


@pytest.mark.parametrize("name", CHANGES)
def test_manifest_with_one_wrong_field(kit, place, good, name):
    manifest = place.manifest(good.path, **CHANGES[name])
    kit.refused(kit.ask(manifest, good.lon, good.lat), "MANIFEST_INVALID")


@pytest.mark.parametrize("field", FIELDS)
def test_manifest_with_a_missing_field(kit, place, good, field):
    manifest = place.manifest(good.path, drop=[field])
    kit.refused(kit.ask(manifest, good.lon, good.lat), "MANIFEST_INVALID")


RAW = {
    "bom": lambda text: b"\xef\xbb\xbf" + text,
    "not-utf8": lambda text: text.replace(b'"v1.5"', b'"\xff"'),
    "utf16": lambda text: text.decode().encode("utf-16"),
    "not-json": lambda text: text[:-1],
    "array": lambda text: b"[" + text + b"]",
    "text": lambda text: b'"' + MARK.encode() + b'"',
    "empty": lambda text: b"",
    "duplicate": lambda text: text[:-1] + b', "edition": "v1.5"}',
    "nan": lambda text: text[:-1] + b', "bytes": NaN}',
    "infinity": lambda text: text.replace(
        b'"manifest_version": 1', b'"manifest_version": Infinity'
    ),
    "trailing": lambda text: text + b"{}",
    "deep": lambda text: b"[" * 16_000,
    "deep-inside": lambda text: text[:-1] + b', "x": ' + b"[" * 7_000 + b"]" * 7_000 + b"}",
}


@pytest.mark.parametrize("name", RAW)
def test_manifest_that_is_not_exact_json(kit, place, good, name):
    raw = RAW[name](json.dumps(place.fields(good.path)).encode("utf-8"))
    kit.refused(kit.ask(place.manifest(raw=raw), good.lon, good.lat), "MANIFEST_INVALID")


def test_every_field_is_checked_before_the_tile_path(kit, place, good):
    manifest = place.manifest(good.path, path="relative", edition="v1.4")
    kit.refused(kit.ask(manifest, good.lon, good.lat), "MANIFEST_INVALID")


def test_digest_may_be_in_either_case(kit, place, good):
    digest = place.fields(good.path)["sha256"]
    done = kit.ask(place.manifest(good.path, sha256=digest.upper()), good.lon, good.lat)
    assert (done.code, done.err) == (0, "")
    assert json.loads(done.out)["source"]["sha256"] == digest


# --- 5.3 Size and digest. ---


@pytest.mark.parametrize("difference", [-1, 1])
def test_size_differs(kit, place, good, difference):
    manifest = place.manifest(good.path, bytes=len(good.data) + difference)
    kit.refused(kit.ask(manifest, good.lon, good.lat), "TILE_SIZE")


def test_largest_allowed_size_in_the_manifest_reaches_the_size_check(kit, place, good):
    manifest = place.manifest(good.path, bytes=67_108_864)
    kit.refused(kit.ask(manifest, good.lon, good.lat), "TILE_SIZE")


def test_size_is_checked_before_the_digest(kit, place, good):
    manifest = place.manifest(good.path, bytes=len(good.data) + 1, sha256="0" * 64)
    kit.refused(kit.ask(manifest, good.lon, good.lat), "TILE_SIZE")


def test_same_size_other_digest(kit, place, good):
    tile = place.save(good.data)
    manifest = place.manifest(tile)
    changed = bytearray(good.data)
    at = good.data.index(kit.GARBAGE)  # a block that the program never decodes
    changed[at] ^= 1
    tile.write_bytes(changed)
    kit.refused(kit.ask(manifest, good.lon, good.lat), "TILE_DIGEST")


# --- 6.1 Opening within bounds. ---


def test_not_a_tiff(kit, place, good):
    tile = place.save(MARK.encode() * 100)
    kit.refused(kit.ask(place.manifest(tile), good.lon, good.lat), "TIFF_UNREADABLE")


def with_description(kit, data, length, times=1):
    text = b"a" * (length - 1) + b"\0"
    return kit.edit_page(data, repeat=(kit.DESCRIPTION, kit.ASCII, text, times))


@pytest.mark.parametrize(
    ("length", "times", "accepted"),
    [(131_072, 1, True), (131_073, 1, False), (120_000, 20, True), (120_000, 45, False)],
    ids=["one-read-at-limit", "one-read-over", "total-under", "total-over"],
)
def test_metadata_read_limits(kit, place, good, length, times, accepted):
    kit.require_pinned_tifffile()
    tile = place.save(with_description(kit, good.data, length, times))
    done = kit.ask(place.manifest(tile), good.lon, good.lat)
    if accepted:
        assert (done.code, done.err) == (0, "")
    else:
        kit.refused(done, "TIFF_LIMIT")


def test_limit_wins_over_a_failed_header_check(kit, place, good):
    kit.require_pinned_tifffile()
    data = kit.edit_page(good.data, put=[kit.geokeys({1024: 1, 1025: 1, 2048: 4326})])
    tile = place.save(with_description(kit, data, 131_073))
    kit.refused(kit.ask(place.manifest(tile), good.lon, good.lat), "TIFF_LIMIT")


def test_huge_offset_table_is_refused_within_memory(kit, place, good):
    kit.require_pinned_tifffile()
    table = bytes(64_000_000)
    tile = place.save(kit.edit_page(good.data, put=[(kit.OFFSETS, kit.LONG, table)]))
    assert tile.stat().st_size <= 64 * 1024 * 1024
    manifest = place.manifest(tile)
    arguments = ["water-history", *kit.arguments_for(manifest, good.lon, good.lat)]
    seen = kit.watch(arguments, place.folder)
    kit.refused(seen, "TIFF_LIMIT")
    assert seen.peak is not None and seen.peak <= 384 * 1024 * 1024


@pytest.mark.parametrize("kind", ["long", "circular"])
def test_endless_page_chains(kit, place, good, kind):
    if kind == "long":
        data = kit.longer_chain(good.data, 5_000)
    else:
        data = kit.circular_chain(good.data)
    manifest = place.manifest(place.save(data))
    arguments = ["water-history", *kit.arguments_for(manifest, good.lon, good.lat)]
    done = kit.watch(arguments, place.folder, timeout=60)
    assert done.peak is not None and done.peak <= 384 * 1024 * 1024
    assert done.out == ""
    lines = [
        f"Cannot give a result. [{code}] {kit.MESSAGES[code]}\n"
        for code in ("PAGES", "TIFF_UNREADABLE")
    ]
    assert done.code == 2 and done.err in lines


def test_library_log_records_and_warnings_do_not_reach_stderr(kit, place, good):
    # A tag with a field type that does not exist: tifffile logs it and carries on.
    data = kit.edit_page(good.data, put=[(65_000, 99, b"x")])
    done = kit.ask(place.manifest(place.save(data)), good.lon, good.lat)
    assert (done.code, done.err) == (0, "")


def test_log_records_are_silent_when_refusing(kit, place, good):
    data = kit.edit_page(good.data, put=[(65_000, 99, b"x"), (kit.ORIENTATION, kit.SHORT, [3])])
    done = kit.ask(place.manifest(place.save(data)), good.lon, good.lat)
    kit.refused(done, "ORIGIN")


# --- 6.2 Header checks: each file differs from the good one in one thing. ---


def put(code, kind, *values):
    return lambda kit, data: kit.edit_page(data, put=[(code, kind, list(values))])


def drop(code):
    return lambda kit, data: kit.edit_page(data, drop=[code])


def keys(**changes):
    names = {"model": 1024, "raster": 1025, "crs": 2048}

    def change(kit, data):
        found = dict(kit.GOOD_KEYS)
        for name, value in changes.items():
            if value is None:
                del found[names[name]]
            else:
                found[names[name]] = value
        return kit.edit_page(data, put=[kit.geokeys(found)])

    return change


def scale(x=0.00025, y=0.00025):
    return put(33550, 12, x, y, 0.0)


def tie(x=0.0, y=0.0, lon=20.0, lat=60.0):
    return put(33922, 12, x, y, 0.0, lon, lat, 0.0)


def page(number, **change):
    return lambda kit, data: kit.edit_page(data, page=number, **change)


def nodata(text):
    return lambda kit, data: kit.edit_page(data, put=[(kit.NODATA, kit.ASCII, text)])


def striped(kit, data):
    offsets, counts = kit.block_table(data)
    return kit.edit_page(
        data,
        put=[(273, 4, offsets), (278, 4, [1024]), (279, 4, counts)],
        drop=[322, 323, 324, 325],
    )


def one_page(kit, data):
    out = bytearray(data)
    first = kit.ifd_offsets(out)[0]
    struct.pack_into("<I", out, kit.next_field(out, first), 0)
    return bytes(out)


def table(code, length):
    def change(kit, data):
        offsets, counts = kit.block_table(data)
        values = offsets if code == 324 else counts
        return kit.edit_page(data, put=[(code, 4, (values + values[-1:])[:length])])

    return change


def pages(total):
    return lambda kit, data: kit.longer_chain(data, total - 7)


SHORT, LONG, DOUBLE = 3, 4, 12
NAN = math.nan
REFUSED = {
    "no-pages": (lambda kit, data: b"II*\0" + bytes(4), "PAGES"),
    "17-pages": (pages(17), "PAGES"),
    "first-page-reduced": (page(0, put=[(254, LONG, [1])]), "PAGES"),
    "later-page-full": (page(3, drop=[254]), "PAGES"),
    "later-page-type-2": (page(6, put=[(254, LONG, [2])]), "PAGES"),
    "later-page-type-3": (page(1, put=[(254, LONG, [3])]), "PAGES"),
    "width": (put(256, LONG, 39_999), "IMAGE"),
    "height": (put(257, LONG, 39_999), "IMAGE"),
    "samples": (put(277, SHORT, 3), "IMAGE"),
    "bits": (put(258, SHORT, 16), "IMAGE"),
    "signed": (put(339, SHORT, 2), "IMAGE"),
    "planar": (put(284, SHORT, 2), "IMAGE"),
    "bit-order": (put(266, SHORT, 2), "IMAGE"),
    "projected": (keys(model=1), "CRS"),
    "no-model": (keys(model=None), "CRS"),
    "other-crs": (keys(crs=4258), "CRS"),
    "no-crs": (keys(crs=None), "CRS"),
    "pixel-is-point": (keys(raster=2), "CRS"),
    "no-raster-type": (keys(raster=None), "CRS"),
    "no-geokeys": (drop(34735), "CRS"),
    "scale-x": (scale(x=0.00025 + 2e-12), "SCALE"),
    "scale-y": (scale(y=0.00025 - 2e-12), "SCALE"),
    "scale-nan": (scale(x=NAN), "SCALE"),
    "scale-negative": (scale(y=-0.00025), "SCALE"),
    "no-scale": (drop(33550), "SCALE"),
    "raster-x": (tie(x=1.0), "ORIGIN"),
    "raster-y": (tie(y=1.0), "ORIGIN"),
    "longitude": (tie(lon=20 + 2e-9), "ORIGIN"),
    "latitude": (tie(lat=60 - 2e-9), "ORIGIN"),
    "origin-nan": (tie(lon=NAN), "ORIGIN"),
    "no-tiepoint": (drop(33922), "ORIGIN"),
    "two-tiepoints": (put(33922, DOUBLE, 0, 0, 0, 20, 60, 0, 1, 1, 0, 21, 59, 0), "ORIGIN"),
    "transformation": (
        put(34264, DOUBLE, 0.00025, 0, 0, 20, 0, -0.00025, 0, 60, 0, 0, 0, 0, 0, 0, 0, 1),
        "ORIGIN",
    ),
    "orientation": (put(274, SHORT, 3), "ORIGIN"),
    "nodata-zero": (nodata(b"0\0"), "NODATA"),
    "nodata-other": (nodata(b"254\0"), "NODATA"),
    "nodata-leading-space": (nodata(b" 255\0"), "NODATA"),
    "nodata-decimal": (nodata(b"255.0\0"), "NODATA"),
    "tile-width": (put(322, LONG, 512), "LAYOUT"),
    "tile-length": (put(323, LONG, 512), "LAYOUT"),
    "uncompressed": (put(259, SHORT, 1), "LAYOUT"),
    "old-deflate": (put(259, SHORT, 32_946), "LAYOUT"),
    "predictor-3": (put(317, SHORT, 3), "LAYOUT"),
    "offsets-short": (table(324, 1599), "LAYOUT"),
    "offsets-long": (table(324, 1601), "LAYOUT"),
    "counts-short": (table(325, 1599), "LAYOUT"),
    "counts-long": (table(325, 1601), "LAYOUT"),
    "striped": (striped, "LAYOUT"),
}
ACCEPTED = {
    "16-pages": pages(16),
    "one-page": one_page,
    "unsigned-format": put(339, SHORT, 1),
    "planar-1": put(284, SHORT, 1),
    "bit-order-1": put(266, SHORT, 1),
    "scale-within": scale(x=0.00025 + 5e-13, y=0.00025 - 5e-13),
    "origin-within": tie(lon=20 + 5e-10, lat=60 - 5e-10),
    "orientation-1": put(274, SHORT, 1),
    "nodata-255": nodata(b"255\0"),
    "nodata-padded": nodata(b"255 \0\0"),
}


@pytest.mark.parametrize("name", REFUSED)
def test_header_check(kit, place, good, name):
    change, code = REFUSED[name]
    tile = place.save(change(kit, good.data))
    kit.refused(kit.ask(place.manifest(tile), good.lon, good.lat), code)


@pytest.mark.parametrize("name", ACCEPTED)
def test_header_variation_that_is_allowed(kit, place, good, name):
    tile = place.save(ACCEPTED[name](kit, good.data))
    done = kit.ask(place.manifest(tile), good.lon, good.lat)
    assert (done.code, done.err) == (0, "")


@pytest.mark.parametrize(
    ("first", "second", "code"),
    [
        ("first-page-reduced", "width", "PAGES"),
        ("width", "other-crs", "IMAGE"),
        ("other-crs", "scale-x", "CRS"),
        ("scale-x", "longitude", "SCALE"),
        ("longitude", "nodata-zero", "ORIGIN"),
        ("nodata-zero", "uncompressed", "NODATA"),
    ],
)
def test_the_first_failing_header_check_decides(kit, place, good, first, second, code):
    data = REFUSED[first][0](kit, REFUSED[second][0](kit, good.data))
    kit.refused(kit.ask(place.manifest(place.save(data)), good.lon, good.lat), code)


# --- 6.3 Blocks. ---


def raw_of(kit, good):
    index = kit.block_of(good.row, good.col)
    return index, kit.stored(kit.raw_tile(kit.pattern, index), 1)


def padded(raw, length):
    """A valid zlib stream of exactly `length` bytes, filled out with stored blocks."""
    # An empty stored block takes 5 bytes and a stored block of one byte takes 6.
    for ones in range(64):
        packer = zlib.compressobj(6, zlib.DEFLATED, -15)
        body = packer.compress(raw[ones:]) + packer.flush()
        empties, rest = divmod(length - 6 - len(body) - 6 * ones, 5)
        if rest == 0 and empties >= 0:
            break
    filled = b"".join(b"\x00\x01\x00\xfe\xff" + raw[i : i + 1] for i in range(ones))
    filled += b"\x00\x00\x00\xff\xff" * empties
    stream = b"\x78\x01" + filled + body + zlib.adler32(raw).to_bytes(4, "big")
    assert len(stream) == length and zlib.decompress(stream) == raw
    return stream


@cache
def bomb():
    """A valid zlib stream of 1 GiB of zeros, made by repeating one compressed 4 MiB segment."""
    packer = zlib.compressobj(9, zlib.DEFLATED, -15)
    segment = packer.compress(bytes(1 << 22)) + packer.flush(zlib.Z_FULL_FLUSH)
    # Adler-32 of n zeros: the low half stays 1 and the high half is n modulo 65521.
    checksum = (((1 << 30) % 65521) << 16 | 1).to_bytes(4, "big")
    stream = b"\x78\xda" + segment * 256 + b"\x03\x00" + checksum
    assert len(stream) <= 2_097_152
    return stream


DAMAGE = {
    "one-byte-short": lambda raw: zlib.compress(raw[:-1]),
    "one-byte-long": lambda raw: zlib.compress(raw + b"\0"),
    "bomb": lambda raw: bomb(),
    "wrong-checksum": lambda raw: zlib.compress(raw)[:-1] + bytes([zlib.compress(raw)[-1] ^ 1]),
    "cut-checksum": lambda raw: zlib.compress(raw)[:-4],
    "cut-stream": lambda raw: zlib.compress(raw)[: len(zlib.compress(raw)) // 2],
    "trailing-byte": lambda raw: zlib.compress(raw) + b"\0",
    "garbage": lambda raw: b"not a zlib stream",
    "raw-deflate": lambda raw: zlib.compress(raw)[2:-4],
}


@pytest.mark.parametrize("name", DAMAGE)
@pytest.mark.parametrize("predictor", [1, 2])
def test_damaged_block(kit, place, good, name, predictor):
    index = kit.block_of(good.row, good.col)
    raw = kit.stored(kit.raw_tile(kit.pattern, index), predictor)
    tile = kit.write_tiff(place.path(), {index: DAMAGE[name](raw)}, predictor=predictor)
    kit.refused(kit.ask(place.manifest(tile), good.lon, good.lat), "TILE_DATA")


@pytest.mark.parametrize(("length", "accepted"), [(2_097_152, True), (2_097_153, False)])
def test_compressed_block_size_limit(kit, place, good, length, accepted):
    index, raw = raw_of(kit, good)
    stream = padded(raw, length)
    assert len(stream) == length
    tile = kit.write_tiff(place.path(), {index: stream})
    done = kit.ask(place.manifest(tile), good.lon, good.lat)
    if accepted:
        kit.answered(
            done,
            kit.expected_json(kit.pattern, good.row, good.col, place.fields(tile)["sha256"]),
        )
    else:
        kit.refused(done, "TILE_DATA")


@pytest.mark.parametrize("name", ["zero-offset", "zero-count", "past-the-end", "both-zero"])
def test_block_entry_out_of_range(kit, place, good, name):
    index = kit.block_of(good.row, good.col)
    count = kit.block_table(good.data)[1][index]
    change = {
        "zero-offset": {"offset": 0},
        "zero-count": {"count": 0},
        "both-zero": {"offset": 0, "count": 0},
        "past-the-end": {},
    }[name]
    data = kit.set_block(good.data, index, **change)
    if name == "past-the-end":
        # Change the number in place, so that the file length stays what it is compared with.
        data = bytearray(kit.set_block(good.data, index, offset=1))
        table = dict(kit.entries(data, kit.ifd_offsets(data)[0])[0])[kit.OFFSETS]
        at = struct.unpack_from("<I", table, 8)[0] + 4 * index
        struct.pack_into("<I", data, at, len(data) - count + 1)
        data = bytes(data)
        assert kit.block_table(data)[0][index] + count == len(data) + 1
    kit.refused(kit.ask(place.manifest(place.save(data)), good.lon, good.lat), "TILE_DATA")


def test_damage_in_the_last_of_four_blocks(kit, place):
    row, col = 5120, 23552
    indexes = kit.blocks_for([(row, col)])
    assert len(indexes) == 4
    blocks = {i: zlib.compress(kit.stored(kit.raw_tile(kit.pattern, i), 1), 1) for i in indexes}
    blocks[indexes[-1]] += b"\0"
    tile = kit.write_tiff(place.path(), blocks)
    kit.refused(kit.ask(place.manifest(tile), *kit.centre_of(row, col)), "TILE_DATA")


def test_damage_is_reported_before_a_reserved_value(kit, place):
    row, col = 5120, 23552
    values = kit.with_cells(kit.pattern, {(row - 2, col - 3): 101})
    indexes = kit.blocks_for([(row, col)])
    blocks = {i: zlib.compress(kit.stored(kit.raw_tile(values, i), 1), 1) for i in indexes}
    blocks[indexes[-1]] += b"\0"
    tile = kit.write_tiff(place.path(), blocks)
    kit.refused(kit.ask(place.manifest(tile), *kit.centre_of(row, col)), "TILE_DATA")


def test_bomb_stays_within_memory(kit, place, good):
    index = kit.block_of(good.row, good.col)
    tile = kit.write_tiff(place.path(), {index: bomb()})
    manifest = place.manifest(tile)
    arguments = ["water-history", *kit.arguments_for(manifest, good.lon, good.lat)]
    seen = kit.watch(arguments, place.folder)
    kit.refused(seen, "TILE_DATA")
    assert seen.peak is not None and seen.peak <= 384 * 1024 * 1024
