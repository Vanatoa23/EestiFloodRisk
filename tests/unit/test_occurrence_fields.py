"""A field that is present but unreadable is not absent (amendment A2, added to section 6.2).

tifffile leaves out a field with an unknown type or an impossible offset. Each file here is correct
apart from one such field, and its manifest matches it. Synthetic files only.
"""

import struct

import pytest

UNKNOWN_TYPE = 99
# The predictor 2 file holds one value everywhere. Its stored differences are then that value and
# zeros, all legal, so reading it as predictor 1 gives a wrong answer and not a refusal.
STEADY = 37
FAR = 0xFFFF_FF00  # an offset far past the end of any file made here
SOFTWARE_TEXT = b"synthetic\0"

# code, field type, a value that would disqualify the file if it could be read, the answer
FIELDS = {
    "subfile-type": (254, "LONG", [1], "PAGES"),
    "bit-order": (266, "SHORT", [2], "IMAGE"),
    "samples": (277, "SHORT", [3], "IMAGE"),
    "planar": (284, "SHORT", [2], "IMAGE"),
    "sample-format": (339, "SHORT", [2], "IMAGE"),
    "orientation": (274, "SHORT", [3], "ORIGIN"),
    "transformation": (34264, "DOUBLE", [1.0] * 16, "ORIGIN"),
    "no-data": (42113, "ASCII", b"0\0", "NODATA"),
    "predictor": (317, "SHORT", None, "LAYOUT"),  # the file's own predictor
}
COUNT_PAST_FOUR_BYTES = {"SHORT": 3, "LONG": 2, "DOUBLE": 2, "ASCII": 8}


def with_unreadable(kit, data, code, kind, values, fault):
    """A copy whose first page holds the field `code` in a form that cannot be read."""
    data = bytearray(kit.edit_page(data, put=[(code, getattr(kit, kind), values)]))
    first = kit.ifd_offsets(data)[0]
    for index in range(struct.unpack_from("<H", data, first)[0]):
        at = first + 2 + 12 * index
        if struct.unpack_from("<H", data, at)[0] == code:
            if fault == "unknown-type":
                struct.pack_into("<H", data, at + 2, UNKNOWN_TYPE)
            else:
                struct.pack_into("<II", data, at + 4, COUNT_PAST_FOUR_BYTES[kind], FAR)
            return bytes(data)
    raise AssertionError("the field was not written")


@pytest.fixture(scope="module")
def tiles(kit, good, tmp_path_factory):
    """(bytes, values) of one good file for each predictor, around the same cell."""
    folder = tmp_path_factory.mktemp("predictor")
    steady = kit.constant(STEADY)
    second = kit.Place(folder).tile(steady, centres=((good.row, good.col),), predictor=2)
    return {1: (good.data, kit.pattern), 2: (second.read_bytes(), steady)}


@pytest.mark.parametrize("predictor", [1, 2])
@pytest.mark.parametrize("fault", ["unknown-type", "impossible-offset"])
@pytest.mark.parametrize("field", list(FIELDS))
def test_an_unreadable_field_is_refused_by_its_own_check(
    kit, place, good, tiles, field, fault, predictor
):
    code, kind, values, answer = FIELDS[field]
    values = [predictor] if values is None else values
    data = with_unreadable(kit, tiles[predictor][0], code, kind, values, fault)
    manifest = place.manifest(place.save(data))
    kit.refused(kit.ask(manifest, good.lon, good.lat), answer)


@pytest.mark.parametrize("predictor", [1, 2])
@pytest.mark.parametrize("fault", [None, "unknown-type", "impossible-offset"])
def test_a_field_that_no_check_uses_may_be_unreadable(kit, place, good, tiles, fault, predictor):
    """Control: a valid file (no fault), and one whose only fault is in field 305, software."""
    data, values = tiles[predictor]
    if fault:
        data = with_unreadable(kit, data, 305, "ASCII", SOFTWARE_TEXT, fault)
    tile = place.save(data)
    done = kit.ask(place.manifest(tile), good.lon, good.lat)
    sha256 = place.fields(tile)["sha256"]
    kit.answered(done, kit.expected_json(values, good.row, good.col, sha256))
