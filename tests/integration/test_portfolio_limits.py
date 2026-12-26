import os

import pytest
from openpyxl import load_workbook

HORIZONS = (1, 3, 5, 10, 15, 20, 30)
LABEL = "SYNTHETIC - NOT A REAL ESTIMATE"
COLUMNS = (
    "EFR_BASIS",
    "EFR_BASIS_AREA",
    "EFR_BASIS_REASON",
    "EFR_STATUS",
    "EFR_SEGMENT",
    *(f"EFR_P{n:02}_{side}" for n in HORIZONS for side in ("LOW", "CENTRAL", "HIGH")),
    "EFR_PERIL",
    "EFR_SOURCE",
    "EFR_MODEL_VERSION",
    "EFR_DATA_KIND",
)


@pytest.mark.parametrize("over", [0, 1])
def test_portfolio_zip_unpacked_boundary(ef028, over):
    from zipfile import ZipFile

    if os.environ.get("EF028_RUN_LARGE") != "1":
        pytest.skip("Set EF028_RUN_LARGE=1 to run the large boundary cases.")
    with ZipFile(ef028.source) as z:
        filler = 200_000_000 + over - sum(i.file_size for i in z.infolist())
    ef028.rewrite("xl/worksheets/sheet1.xml", lambda data: data + b" " * filler)
    with ZipFile(ef028.source) as z:
        assert sum(i.file_size for i in z.infolist()) == 200_000_000 + over
    if over:
        ef028.bad("INPUT_LIMIT", timeout=240)
    else:
        ef028.good(count=1, timeout=240)


def _a1_workbook(ef028, *, data_rows, original_columns, other_rows=0):
    """Build the specified worksheet extents with small synthetic cells."""
    from openpyxl import Workbook

    workbook = Workbook(write_only=True)
    chosen = workbook.create_sheet(ef028.sheet)
    headers = ["Synthetic ID", "County tag", "City tag", "Building tag", "Segment tag", "Memo"]
    chosen.append(headers + [f"Synthetic {n}" for n in range(original_columns - len(headers))])
    for index in range(data_rows):
        chosen.append([index + 1])
    if other_rows:
        other = workbook.create_sheet("Synthetic second sheet")
        for index in range(other_rows):
            other.append([index + 1])
    workbook.save(ef028.source)
    workbook.close()


def _a1_opt_in():
    if os.environ.get("EF028_RUN_A1") != "1":
        pytest.skip("A1 boundary case reserved for the approved exact-product run.")


def _a1_verify_complete(ef028, *, data_rows, original_columns, other_rows=0):
    workbook = load_workbook(ef028.output, read_only=True)
    try:
        chosen = workbook[ef028.sheet]
        chosen.reset_dimensions()
        records = chosen.iter_rows(values_only=True)
        assert len(next(records)) == original_columns + 30
        marker_index = original_columns + COLUMNS.index("EFR_DATA_KIND")
        seen = 0
        for seen, row in enumerate(records, start=1):
            assert row[0] == seen
            assert row[marker_index] == LABEL
        assert seen == data_rows
        if other_rows:
            other = workbook["Synthetic second sheet"]
            other.reset_dimensions()
            seen = 0
            for seen, row in enumerate(other.iter_rows(values_only=True), start=1):
                assert row == (seen,)
            assert seen == other_rows
    finally:
        workbook.close()


@pytest.mark.parametrize("data_rows", [40_000, 40_001])
def test_portfolio_a1_chosen_row_boundary(ef028, data_rows):
    _a1_opt_in()
    original_columns = 19
    assert (data_rows + 1) * (original_columns + 30) < 2_000_000
    _a1_workbook(ef028, data_rows=data_rows, original_columns=original_columns)
    if data_rows == 40_001:
        ef028.bad("INPUT_LIMIT", timeout=600)
    else:
        if os.name == "nt":
            pytest.skip("A2 exact-limit acceptance is Linux only")
        ef028.good(count=data_rows, timeout=600)
        _a1_verify_complete(ef028, data_rows=data_rows, original_columns=original_columns)


@pytest.mark.parametrize("extra_row", [0, 1])
def test_portfolio_a1_total_used_range_boundary(ef028, extra_row):
    _a1_opt_in()
    data_rows, original_columns = 25_000, 49
    chosen_cells = (data_rows + 1) * (original_columns + 30)
    other_rows = 24_921 + extra_row
    assert chosen_cells + other_rows == 2_000_000 + extra_row
    _a1_workbook(
        ef028, data_rows=data_rows, original_columns=original_columns, other_rows=other_rows
    )
    if extra_row:
        ef028.bad("INPUT_LIMIT", timeout=600)
    else:
        if os.name == "nt":
            pytest.skip("A2 exact-limit acceptance is Linux only")
        result = ef028.good(count=data_rows, timeout=600)
        assert result.peak is not None, "A1 peak process RSS was not sampled"
        assert result.peak <= 1536 * 1024**2, result.peak
        _a1_verify_complete(
            ef028, data_rows=data_rows, original_columns=original_columns, other_rows=other_rows
        )


@pytest.mark.skipif(os.name != "nt", reason="A2 Windows 5,000-row process-memory checkpoint")
def test_portfolio_a2_windows_5000_peak(ef028):
    _a1_opt_in()
    _a1_workbook(ef028, data_rows=5000, original_columns=13)
    result = ef028.good(count=5000, timeout=600)
    assert result.peak is not None, "Windows peak working set was not sampled"
    assert result.peak <= 384 * 1024**2, result.peak
    _a1_verify_complete(ef028, data_rows=5000, original_columns=13)
