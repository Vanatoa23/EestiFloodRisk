"""NUM-01 to NUM-06, NUM-10, NUM-11 and NUM-13 of docs/validation.md. Expected values by hand."""

import numpy as np
import pytest

from eestifloodrisk.errors import InputError
from eestifloodrisk.water import (
    BOTH,
    CANDIDATE,
    NO_LONGER,
    NO_WATER,
    NON_WATER,
    UNKNOWN,
    WATER,
    Observation,
    Pair,
    classify,
    compare,
    ndwi,
)

NAN = float("nan")


def one_cell(green, nir):
    index = ndwi(np.array([[green]]), np.array([[nir]]))
    return index[0, 0], classify(index, np.array([[True]]))[0, 0]


@pytest.mark.parametrize(
    ("green", "nir", "expected_index", "expected_class"),
    [
        pytest.param(0.30, 0.10, 0.50, WATER, id="NUM-01"),
        pytest.param(0.10, 0.30, -0.50, NON_WATER, id="NUM-02"),
        pytest.param(0.20, 0.20, 0.0, NON_WATER, id="NUM-03"),
        pytest.param(0.25, 0.0, 1.0, WATER, id="one band zero"),
        pytest.param(1.20, 0.40, 0.50, WATER, id="reflectance above one"),
    ],
)
def test_defined_index(green, nir, expected_index, expected_class):
    index, water = one_cell(green, nir)
    assert index == pytest.approx(expected_index, abs=1e-6)
    assert water == expected_class


@pytest.mark.parametrize(
    ("green", "nir"),
    [
        pytest.param(0.0, 0.0, id="NUM-04"),
        pytest.param(NAN, 0.1, id="NUM-05 green missing"),
        pytest.param(0.1, NAN, id="NUM-05 nir missing"),
        pytest.param(float("inf"), 0.1, id="NUM-05 infinite"),
        pytest.param(-0.01, 0.1, id="negative green"),
        pytest.param(0.02, -0.01, id="NUM-13 negative nir"),
    ],
)
def test_undefined_index_is_unknown(green, nir):
    index, water = one_cell(green, nir)
    assert np.isnan(index)
    assert water == UNKNOWN


def observation(green_dn, nir_dn, scl, offsets=(-1000, -1000), green_flag=0, nir_flag=0):
    flags = [np.full_like(scl, flag) for flag in (green_flag, nir_flag)]
    return Observation.from_digital_numbers(
        np.array(green_dn), np.array(nir_dn), *flags, np.array(scl), *offsets, 10000, 0, 65535
    )


@pytest.mark.parametrize("scl", [0, 1, 2, 3, 7, 8, 9, 10, 11])
def test_num_06_quality_mask_beats_a_valid_water_index(scl):
    result = observation([[4000]], [[2000]], [[scl]])
    assert result.index[0, 0] == 0.5
    assert result.water[0, 0] == UNKNOWN
    assert result.unknown_reason(0, 0).startswith("quality layer")


@pytest.mark.parametrize("flags", [{"green_flag": 1}, {"nir_flag": 1}])
def test_either_band_quality_mask_beats_a_usable_quality_class(flags):
    result = observation([[4000]], [[2000]], [[6]], **flags)
    assert result.index[0, 0] == 0.5
    assert result.water[0, 0] == UNKNOWN
    assert "own quality mask" in result.unknown_reason(0, 0)


@pytest.mark.parametrize("scl", [4, 5, 6])
def test_usable_quality_classes_never_decide_the_water_class(scl):
    assert observation([[4000]], [[2000]], [[scl]]).water[0, 0] == WATER
    assert observation([[2000]], [[4000]], [[scl]]).water[0, 0] == NON_WATER


def test_offset_changes_the_result_and_is_applied():
    # DN 1200 and 1100: without the offset 100/2300; with it (200-100)/(200+100) = 1/3.
    assert observation([[1200]], [[1100]], [[4]]).index[0, 0] == pytest.approx(1 / 3, abs=1e-6)
    without = observation([[1200]], [[1100]], [[4]], offsets=(0, 0)).index[0, 0]
    assert without == pytest.approx(100 / 2300, abs=1e-6)
    # Separate offsets: green 1200 - 1000 = 200, NIR 1100 - 500 = 600.
    mixed = observation([[1200]], [[1100]], [[4]], offsets=(-1000, -500)).index[0, 0]
    assert mixed == pytest.approx(-0.5, abs=1e-6)


@pytest.mark.parametrize(
    ("green_dn", "nir_dn", "reason"),
    [
        (0, 2000, "no data"),
        (4000, 0, "no data"),
        (65535, 2000, "saturated"),
        (4000, 65535, "saturated"),
        (900, 2000, "negative"),
        (1000, 1000, "undefined"),
    ],
)
def test_unknown_cells_explain_why(green_dn, nir_dn, reason):
    result = observation([[green_dn]], [[nir_dn]], [[4]])
    assert result.water[0, 0] == UNKNOWN
    assert reason in result.unknown_reason(0, 0)


@pytest.mark.parametrize(
    ("green_dn", "nir_dn", "at_minus", "at_zero", "at_plus"),
    [
        # The offset -1000 applies to both bands. One count is one digital number of green.
        # Classes by hand at the thresholds -0.10, 0 and +0.10; water only if strictly above.
        pytest.param(1899, 2100, NON_WATER, NON_WATER, NON_WATER, id="-201/1999, below -0.10"),
        pytest.param(1900, 2100, NON_WATER, NON_WATER, NON_WATER, id="-200/2000, exactly -0.10"),
        pytest.param(1901, 2100, WATER, NON_WATER, NON_WATER, id="-199/2001, above -0.10"),
        pytest.param(1999, 2000, WATER, NON_WATER, NON_WATER, id="-1/1999, below 0"),
        pytest.param(2000, 2000, WATER, NON_WATER, NON_WATER, id="exactly 0"),
        pytest.param(2001, 2000, WATER, WATER, NON_WATER, id="1/2001, above 0"),
        pytest.param(2099, 1900, WATER, WATER, NON_WATER, id="199/1999, below +0.10"),
        pytest.param(2100, 1900, WATER, WATER, NON_WATER, id="200/2000, exactly +0.10"),
        pytest.param(2101, 1900, WATER, WATER, WATER, id="201/2001, above +0.10"),
    ],
)
def test_each_threshold_and_one_count_either_side(green_dn, nir_dn, at_minus, at_zero, at_plus):
    result = observation([[green_dn]], [[nir_dn]], [[4]])
    usable = np.array([[True]])
    assert classify(result.index, usable, -0.10)[0, 0] == at_minus
    assert result.water[0, 0] == at_zero
    assert classify(result.index, usable, 0.10)[0, 0] == at_plus
    assert bool(result.sensitive[0, 0]) is (len({at_minus, at_zero, at_plus}) > 1)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"scl": [[12]]}, "undefined classes"),
        ({"green_flag": 2}, "quality flags"),
        ({"nir_flag": 2}, "quality flags"),
        ({"green_dn": [[-1]]}, "outside 0 to 65535"),
        ({"nir_dn": [[65536]]}, "outside 0 to 65535"),
        ({"nir_dn": [[1, 2]]}, "different shapes"),
    ],
)
def test_bad_layers_are_rejected(change, message):
    layers = {"green_dn": [[4000]], "nir_dn": [[2000]], "scl": [[4]], **change}
    with pytest.raises(InputError, match=message):
        observation(**layers)


def test_num_10_num_11_and_the_full_comparison_table():
    w, n, u = WATER, NON_WATER, UNKNOWN
    reference = np.array([[w, n, w, n, u, u, u, w, n]])
    event = np.array([[w, w, n, n, w, n, u, u, u]])
    expected = [[BOTH, CANDIDATE, NO_LONGER, NO_WATER, u, u, u, u, u]]
    assert compare(reference, event).tolist() == expected


def date_with_unknown(cells, total=100):
    """A one-row date of stable non-water where the listed cells are cloud."""
    scl = [[9 if i in cells else 4 for i in range(total)]]
    return observation([[2000] * total], [[4000] * total], scl)


@pytest.mark.parametrize(
    ("reference_unknown", "event_unknown", "failures"),
    [
        pytest.param(range(19), [], 0, id="reference 81 %"),
        pytest.param(range(20), [], 0, id="reference 80 %"),
        pytest.param(range(21), [], 1, id="reference 79 %"),
        pytest.param([], range(19), 0, id="event 81 %"),
        pytest.param([], range(20), 0, id="event 80 %"),
        pytest.param([], range(21), 1, id="event 79 %"),
        pytest.param(range(15), range(15, 29), 0, id="joint 71 %"),
        pytest.param(range(15), range(15, 30), 0, id="joint 70 %"),
        pytest.param(range(15), range(15, 31), 1, id="joint 69 %"),
    ],
)
def test_coverage_gates_at_their_boundaries(reference_unknown, event_unknown, failures):
    pair = Pair.build(date_with_unknown(reference_unknown), date_with_unknown(event_unknown))
    assert len(pair.gate_failures) == failures
    category, _ = pair.evidence_at(0, 99)
    if failures:
        assert (pair.comparison == UNKNOWN).all()
        assert category == "insufficient evidence"
    else:
        assert pair.comparison[0, 99] == NO_WATER
        assert category == "usable observation"
