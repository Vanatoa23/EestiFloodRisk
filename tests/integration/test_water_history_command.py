"""The water-history command as a user runs it: exact output, usage errors and conduct.

All files are synthetic (tests/conftest.py).
"""

import pytest

NETWORK = ("socket", "ssl", "http.client", "urllib.request")
ROW, COL = 5_000, 15_000


def mixed(kit):
    """Water, no water and no data in one window."""
    cells = {(ROW, COL): 37, (ROW - 2, COL - 3): 3, (ROW + 2, COL + 3): 88, (ROW, COL + 1): 255}
    cells |= {(ROW - 1, COL + c): 12 for c in range(-3, 4)}
    return kit.with_cells(kit.constant(0), cells)


@pytest.fixture
def scene(kit, place):
    values = mixed(kit)
    tile = place.tile(values, centres=[(ROW, COL)])
    return values, tile, place.manifest(tile)


def test_whole_json_answer(kit, place, scene):
    values, tile, manifest = scene
    done = kit.ask(manifest, *kit.centre_of(ROW, COL))
    kit.answered(done, kit.expected_json(values, ROW, COL, place.fields(tile)["sha256"]))


@pytest.mark.parametrize("form", [["--format", "text"], []], ids=["asked", "default"])
def test_whole_text_answer(kit, scene, form):
    values, _, manifest = scene
    lon, lat = kit.centre_of(ROW, COL)
    done = kit.run("--lon", lon, "--lat", lat, "--manifest", str(manifest), *form)
    kit.answered(done, kit.expected_text(values, ROW, COL))


@pytest.mark.parametrize("value", [0, 255])
def test_text_when_no_cell_has_water(kit, place, value):
    values = kit.constant(value)
    manifest = place.manifest(place.tile(values, centres=[(ROW, COL)]))
    done = kit.ask(manifest, *kit.centre_of(ROW, COL), form="text")
    kit.answered(done, kit.expected_text(values, ROW, COL))


def test_retrieval_date_is_the_one_in_the_manifest(kit, place, scene):
    values, tile, _ = scene
    manifest = place.manifest(tile, retrieved_at="2024-02-29")
    done = kit.ask(manifest, *kit.centre_of(ROW, COL))
    sha = place.fields(tile)["sha256"]
    kit.answered(done, kit.expected_json(values, ROW, COL, sha, "2024-02-29"))


def test_option_order_does_not_matter(kit, scene):
    _, _, manifest = scene
    lon, lat = kit.centre_of(ROW, COL)
    other = kit.run("--format", "json", "--manifest", str(manifest), "--lat", lat, "--lon", lon)
    assert other == kit.ask(manifest, lon, lat)
    assert other.code == 0


def test_exponent_notation_is_a_decimal_number(kit, place, good):
    manifest = place.manifest(good.path)
    done = kit.ask(manifest, "2.3750125e1", good.lat)
    assert done == kit.ask(manifest, good.lon, good.lat)
    assert done.code == 0


BASE = ["--lon", "25", "--lat", "58", "--manifest", "m.json"]


@pytest.mark.parametrize(
    "arguments",
    [
        [],
        BASE[2:],
        BASE[:2] + BASE[4:],
        BASE[:4],
        [*BASE, "--format", "yaml"],
        [*BASE, "--format"],
        [*BASE, "--depth", "1"],
        [*BASE, "extra"],
        [*BASE, "--zzmarkzz"],
        ["--lo", *BASE[1:]],
        ["--lon", "25", "--la", *BASE[3:]],
        [*BASE[:4], "--man", "m.json"],
        [*BASE, "--form", "json"],
        ["--lon", "--lat", "58", "--manifest", "m.json"],
    ],
)
def test_command_line_errors_are_one_fixed_line(kit, arguments):
    kit.refused(kit.run(*arguments), "USAGE")


def test_help_keeps_the_usual_behaviour(kit):
    done = kit.run("--help")
    assert (done.code, done.err) == (0, "")
    assert done.out.startswith("usage: eestifloodrisk water-history")
    for option in ("--lon", "--lat", "--manifest", "--format"):
        assert option in done.out


def test_it_opens_the_manifest_and_the_tile_once_and_writes_nothing(kit, place, scene):
    _, tile, manifest = scene
    before = {p.name: p.read_bytes() for p in place.folder.iterdir()}
    arguments = ["water-history", *kit.arguments_for(manifest, *kit.centre_of(ROW, COL))]
    seen = kit.watch(arguments, place.folder)
    assert (seen.code, seen.err) == (0, "")
    assert sorted(seen.opens) == sorted([str(manifest), str(tile)])
    assert seen.writes == []
    assert {p.name: p.read_bytes() for p in place.folder.iterdir()} == before


@pytest.mark.parametrize("answer", [True, False], ids=["answered", "refused"])
def test_no_network_module_is_loaded(kit, place, scene, answer):
    _, _, manifest = scene
    lon, lat = kit.centre_of(ROW, COL)
    name = manifest if answer else place.folder / "none"
    seen = kit.watch(["water-history", *kit.arguments_for(name, lon, lat)], place.folder)
    if answer:
        assert (seen.code, seen.err) == (0, "")
    else:
        kit.refused(seen, "MANIFEST_PATH")
    assert [m for m in NETWORK if m in seen.modules] == []
    if answer:
        assert "tifffile" in seen.modules


@pytest.mark.parametrize(
    "command",
    [["demo"], ["locate", "--lon", "26.72", "--lat", "58.38"]],
    ids=["demo", "locate"],
)
def test_other_commands_do_not_load_the_tiff_reader(kit, place, scene, command):
    _, _, manifest = scene
    water = ["water-history", *kit.arguments_for(manifest, *kit.centre_of(ROW, COL))]
    assert "tifffile" in kit.watch(water, place.folder).modules
    seen = kit.watch(command, place.folder)
    assert (seen.code, seen.err) == (0, "")
    assert "tifffile" not in seen.modules


def test_memory_of_a_normal_run(kit, place, scene):
    _, _, manifest = scene
    arguments = ["water-history", *kit.arguments_for(manifest, *kit.centre_of(ROW, COL))]
    seen = kit.watch(arguments, place.folder)
    assert (seen.code, seen.err) == (0, "")
    assert seen.peak is not None and 0 < seen.peak <= 384 * 1024 * 1024


def test_a_good_run_does_not_depend_on_the_working_directory(kit, place, scene, tmp_path):
    values, tile, manifest = scene
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    done = kit.ask(manifest, *kit.centre_of(ROW, COL), cwd=elsewhere)
    kit.answered(done, kit.expected_json(values, ROW, COL, place.fields(tile)["sha256"]))
    assert list(elsewhere.iterdir()) == []
