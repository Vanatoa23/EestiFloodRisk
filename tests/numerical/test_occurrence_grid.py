"""Which cell, which window, which values. All files are synthetic (tests/conftest.py).

The expected answer is computed from the same invented pattern that was written into the file.
Each test file holds readable tiles only where the window needs them.
"""

import json

import pytest

UNIT = 10**30
CELL = 25 * 10**25  # 0.00025 degrees in units of 1e-30


def lon_edge(column, nudge=0):
    return 20 * UNIT + column * CELL + nudge


def lat_edge(row, nudge=0):
    return 60 * UNIT - row * CELL + nudge


def check(kit, manifest, fields, values, lon, lat, row, col):
    done = kit.ask(manifest, lon, lat)
    kit.answered(done, kit.expected_json(values, row, col, fields["sha256"]))


def scene(kit, place, centres, values=None, predictor=1):
    values = values or kit.pattern
    tile = place.tile(values, centres=centres, predictor=predictor)
    return place.manifest(tile), place.fields(tile)


# A cell owns its west and its north edge. Edges inside a tile and between tiles.
@pytest.mark.parametrize("column", [15_001, 15_360])
@pytest.mark.parametrize(("nudge", "step"), [(-1, -1), (0, 0), (1, 0)], ids=["west", "on", "east"])
def test_longitude_at_a_cell_edge(kit, place, column, nudge, step):
    row, col = 5_000, column + step
    manifest, fields = scene(kit, place, [(row, col)])
    lon = kit.decimal_text(lon_edge(column, nudge))
    check(kit, manifest, fields, kit.pattern, lon, kit.centre_of(row, col)[1], row, col)


@pytest.mark.parametrize("edge", [5_001, 5_120])
@pytest.mark.parametrize(
    ("nudge", "step"), [(1, -1), (0, 0), (-1, 0)], ids=["north", "on", "south"]
)
def test_latitude_at_a_cell_edge(kit, place, edge, nudge, step):
    row, col = edge + step, 15_000
    manifest, fields = scene(kit, place, [(row, col)])
    lat = kit.decimal_text(lat_edge(edge, nudge))
    check(kit, manifest, fields, kit.pattern, kit.centre_of(row, col)[0], lat, row, col)


@pytest.mark.parametrize(
    ("lon", "lat", "row", "col"),
    [
        ("21.5", "59.9", 400, 6_000),
        ("28.299999999999999999999999999999", "59.9", 400, 33_199),
        ("21.5", "57.400000000000000000000000000001", 10_399, 6_000),
        ("28.299999999999999999999999999999", "57.400000000000000000000000000001", 10_399, 33_199),
    ],
    ids=["north-west", "north-east", "south-west", "south-east"],
)
def test_corners_of_the_area_are_inside(kit, place, lon, lat, row, col):
    manifest, fields = scene(kit, place, [(row, col)])
    check(kit, manifest, fields, kit.pattern, lon, lat, row, col)


@pytest.mark.parametrize(
    ("lon", "lat"),
    [
        ("21.499999999999999999999999999999", "58"),
        ("28.3", "58"),
        ("28.300000000000000000000000000001", "58"),
        ("25", "57.4"),
        ("25", "57.399999999999999999999999999999"),
        ("25", "59.900000000000000000000000000001"),
        ("58.5", "25.5"),
        ("-25", "58"),
        ("25", "-58"),
    ],
)
def test_outside_the_area_is_refused_before_any_file_is_opened(kit, place, lon, lat):
    arguments = ["water-history", *kit.arguments_for(f"{kit.MARK}-no-manifest", lon, lat)]
    seen = kit.watch(arguments, place.folder, watched="no-manifest")
    kit.refused(seen, "OUTSIDE_AREA")
    assert seen.opens == [] and seen.touched == []


@pytest.mark.parametrize("bad", ["", "abc", "nan", "inf", "26,7", "0x1A", " 25", "1e10", "25.5N"])
@pytest.mark.parametrize("which", ["lon", "lat"])
def test_coordinate_that_is_not_a_plain_number(kit, place, bad, which):
    values = {"lon": "25", "lat": "58", which: bad}
    done = kit.ask(place.folder / "none", values["lon"], values["lat"])
    kit.refused(done, "COORDINATE")


def test_more_than_thirty_decimals_is_not_accepted(kit, place):
    done = kit.ask(place.folder / "none", "25." + "1" * 31, "58")
    kit.refused(done, "COORDINATE")


def test_both_coordinates_are_read_before_the_area_is_checked(kit, place):
    done = kit.ask(place.folder / "none", "10", kit.MARK)
    kit.refused(done, "COORDINATE")


# One tile, two tiles across a column edge, two across a row edge, and four.
PLACES = {
    "one-tile": (5_000, 15_000),
    "two-columns": (5_000, 15_360),
    "two-rows": (5_120, 15_000),
    "four-tiles": (5_120, 23_552),
}


@pytest.mark.parametrize("predictor", [1, 2])
@pytest.mark.parametrize("name", PLACES)
def test_every_cell_of_the_window(kit, place, name, predictor):
    row, col = PLACES[name]
    cells = [(r, c) for r in range(row - 2, row + 3) for c in range(col - 3, col + 4)]
    manifest, fields = scene(kit, place, cells, predictor=predictor)

    def one(cell):
        done = kit.ask(manifest, *kit.centre_of(*cell))
        return done.code, done.err, done.out

    for cell, got in zip(cells, kit.parallel(one, cells), strict=True):
        expected = kit.expected_json(kit.pattern, *cell, fields["sha256"])
        assert got == (0, "", expected), cell


ROW, COL = 5_000, 15_000
SPOTS = {"centre": (ROW, COL), "north-west": (ROW - 2, COL - 3), "south-east": (ROW + 2, COL + 3)}


@pytest.mark.parametrize("spot", SPOTS)
@pytest.mark.parametrize("value", [0, 1, 100, 255])
def test_each_kind_of_value(kit, place, spot, value):
    values = kit.with_cells(kit.constant(50), {SPOTS[spot]: value})
    manifest, fields = scene(kit, place, [(ROW, COL)], values)
    check(kit, manifest, fields, values, *kit.centre_of(ROW, COL), ROW, COL)


@pytest.mark.parametrize("value", [0, 255, 100])
def test_window_with_one_value(kit, place, value):
    values = kit.constant(value)
    manifest, fields = scene(kit, place, [(ROW, COL)], values)
    check(kit, manifest, fields, values, *kit.centre_of(ROW, COL), ROW, COL)


def test_different_percentages_are_not_a_different_state(kit, place):
    values = kit.with_cells(kit.constant(1), {(ROW, COL): 100})
    manifest, _ = scene(kit, place, [(ROW, COL)], values)
    done = kit.ask(manifest, *kit.centre_of(ROW, COL))
    assert (done.code, done.err) == (0, "")
    window = json.loads(done.out)["window"]
    assert window["differs_from_centre"] is False
    assert (window["minimum_percent"], window["maximum_percent"]) == (1, 100)


@pytest.mark.parametrize("value", [101, 254])
@pytest.mark.parametrize(
    "cell",
    [
        (ROW, COL),
        (ROW - 2, COL - 3),
        (ROW - 2, COL + 3),
        (ROW + 2, COL - 3),
        (ROW + 2, COL + 3),
    ],
    ids=["centre", "north-west", "north-east", "south-west", "south-east"],
)
def test_reserved_value_anywhere_in_the_window(kit, place, value, cell):
    values = kit.with_cells(kit.constant(0), {cell: value})
    manifest, _ = scene(kit, place, [(ROW, COL)], values)
    kit.refused(kit.ask(manifest, *kit.centre_of(ROW, COL)), "RESERVED_VALUE")


@pytest.mark.parametrize(
    "cell",
    [(ROW - 3, COL), (ROW + 3, COL), (ROW, COL - 4), (ROW, COL + 4)],
    ids=["north", "south", "west", "east"],
)
def test_reserved_value_just_outside_the_window_is_not_looked_at(kit, place, cell):
    values = kit.with_cells(kit.constant(7), {cell: 101})
    manifest, fields = scene(kit, place, [(ROW, COL)], values)
    check(kit, manifest, fields, kit.constant(7), *kit.centre_of(ROW, COL), ROW, COL)


def test_absent_tiles_outside_the_window_do_not_matter(kit, place):
    # Every other tile is absent: offset 0 and length 0.
    tile = place.tile(centres=[(ROW, COL)])
    data = tile.read_bytes()
    offsets, counts = kit.block_table(data)
    needed = kit.block_of(ROW, COL)
    offsets = [o if i == needed else 0 for i, o in enumerate(offsets)]
    counts = [c if i == needed else 0 for i, c in enumerate(counts)]
    tile.write_bytes(kit.edit_page(data, put=[(324, 4, offsets), (325, 4, counts)]))
    fields = place.fields(tile)
    check(kit, place.manifest(tile), fields, kit.pattern, *kit.centre_of(ROW, COL), ROW, COL)
