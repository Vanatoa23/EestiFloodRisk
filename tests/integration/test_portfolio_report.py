import math
import statistics

import pytest
from openpyxl import load_workbook
from openpyxl.chart import BarChart

HORIZONS = (1, 3, 5, 10, 15, 20, 30)
LABEL = "SYNTHETIC - NOT A REAL ESTIMATE"
NOTE = "Average of row estimates. Not a portfolio loss, joint probability or risk rating."
ROW_CASES = (
    (
        ("same", "  õuna  MAAKOND ", "Po\u0303dra  LINN", 81, " äri ", 7),
        ("BUILDING", "MATCHED", "MODELLED", "COMMERCIAL", (0, 0.1, 1)),
    ),
    (
        ("same", "Õuna maakond", "Põdra linn", "Unsupported tag", "Elamu", 8),
        (
            "MUNICIPALITY_AVERAGE",
            "BUILDING_UNSUPPORTED",
            "BOUNDED",
            "RESIDENTIAL",
            (0.2, None, 0.8),
        ),
    ),
    (
        (None, "Õuna maakond", "Unlisted city", "Unlisted building", "Else", 9),
        (
            "COUNTY_AVERAGE",
            "BUILDING_NOT_FOUND; MUNICIPALITY_NOT_FOUND",
            "MODELLED",
            "UNKNOWN",
            (0.1, 0.3, 0.6),
        ),
    ),
    (
        ("r4", "Other county", "Other city", None, None, 10),
        (
            "NATIONAL_AVERAGE",
            "BUILDING_MISSING; MUNICIPALITY_UNSUPPORTED; COUNTY_UNSUPPORTED",
            "MODELLED",
            "UNKNOWN",
            (0.05, 0.4, 0.7),
        ),
    ),
    (
        ("r5", "Unknown county", None, None, None, 11),
        (
            "NATIONAL_AVERAGE",
            "BUILDING_MISSING; MUNICIPALITY_MISSING; COUNTY_NOT_FOUND",
            "MODELLED",
            "UNKNOWN",
            (0.05, 0.4, 0.7),
        ),
    ),
    (
        ("r6", "Other county", "Põdra linn", 81, "Äri", 12),
        (
            "NATIONAL_AVERAGE",
            "LOCATION_CONFLICT",
            "MODELLED",
            "COMMERCIAL",
            (0.05, 0.4, 0.7),
        ),
    ),
    (
        ("r7", "Õuna maakond", "Other city", "Unsupported tag", "Äri", 13),
        (
            "NATIONAL_AVERAGE",
            "LOCATION_CONFLICT",
            "MODELLED",
            "COMMERCIAL",
            (0.05, 0.4, 0.7),
        ),
    ),
    (
        ("r8", "Õuna maakond", "Põdra linn", "High tag", "Elamu", 14),
        ("BUILDING", "MATCHED", "MODELLED", "RESIDENTIAL", (1, 1, 1)),
    ),
    (
        ("r9", "Õuna maakond", "Põdra linn", "\uff18\uff11", "\uff21", 15),
        (
            "MUNICIPALITY_AVERAGE",
            "BUILDING_NOT_FOUND",
            "BOUNDED",
            "UNKNOWN",
            (0.2, None, 0.8),
        ),
    ),
    (
        ("r10", None, None, None, None, 16),
        (
            "NATIONAL_AVERAGE",
            "BUILDING_MISSING; MUNICIPALITY_MISSING; COUNTY_MISSING",
            "MODELLED",
            "UNKNOWN",
            (0.05, 0.4, 0.7),
        ),
    ),
)


def _check_numeric_report(wb, rows, blank_count, repeated_ids, missing_ids):
    from collections import Counter
    from decimal import Decimal

    summary = wb["Summary"]
    expected_counts = {
        "blank": blank_count,
        "repeated_ids": repeated_ids,
        "missing_ids": missing_ids,
    }
    for key, field, domain in (
        (
            "basis",
            "EFR_BASIS",
            ("BUILDING", "MUNICIPALITY_AVERAGE", "COUNTY_AVERAGE", "NATIONAL_AVERAGE"),
        ),
        ("status", "EFR_STATUS", ("MODELLED", "BOUNDED", "UNSUPPORTED")),
        ("segment", "EFR_SEGMENT", ("RESIDENTIAL", "COMMERCIAL", "UNKNOWN")),
    ):
        counter = Counter(r[field].value for r in rows)
        for value in domain:
            expected_counts[f"{key}.{value}"] = counter[value]
    labels = ["Rows with data", "Blank rows", "Repeated row ids", "Missing row ids"]
    counters = [len(rows), *(expected_counts[k] for k in ("blank", "repeated_ids", "missing_ids"))]
    for key, value in list(expected_counts.items())[3:]:
        labels.append(key.split(".")[1])
        counters.append(value)
    labels += ["Peril", "Source", "Model version"]
    counters += [rows[0][col].value for col in ("EFR_PERIL", "EFR_SOURCE", "EFR_MODEL_VERSION")]
    assert list(summary.iter_rows(min_row=4, max_row=20, max_col=2, values_only=True)) == list(
        zip(labels, counters, strict=True)
    )
    horizons = wb["Horizons"]
    assert tuple(c.value for c in horizons[4]) == (
        "Years",
        "Rows with range",
        "Mean low",
        "Mean high",
        "Rows with central",
        "Mean central",
        "Median central",
        "Lowest central",
        "Highest central",
    )
    distribution = wb["Distribution"]
    assert tuple(c.value for c in distribution[4]) == ("Central value", *HORIZONS)
    assert [distribution.cell(i, 1).value for i in range(5, 17)] == [
        *(f"{n}-{n + 10}%" for n in range(0, 100, 10)),
        "Range only",
        "No supported value",
    ]
    for col, n in enumerate(HORIZONS, start=2):
        assert horizons.cell(col + 3, 1).value == n
        low = [r[f"EFR_P{n:02}_LOW"].value for r in rows]
        high = [r[f"EFR_P{n:02}_HIGH"].value for r in rows]
        center = [r[f"EFR_P{n:02}_CENTRAL"].value for r in rows]
        supported = [i for i, x in enumerate(low) if x is not None]
        modeled = [x for x in center if x is not None]
        expected = {
            "range_count": len(supported),
            "low_mean": math.fsum(low[i] for i in supported) / len(supported)
            if supported
            else None,
            "high_mean": math.fsum(high[i] for i in supported) / len(supported)
            if supported
            else None,
            "central_count": len(modeled),
            "central_mean": math.fsum(modeled) / len(modeled) if modeled else None,
            "central_median": statistics.median(modeled) if modeled else None,
            "central_min": min(modeled) if modeled else None,
            "central_max": max(modeled) if modeled else None,
        }
        for metric_col, (metric, val) in enumerate(expected.items(), start=2):
            observed = horizons.cell(col + 3, metric_col).value
            if val is None or metric.endswith("_count"):
                assert observed == val, (n, metric)
            else:
                assert isinstance(observed, (int, float))
                assert observed == pytest.approx(val, rel=0, abs=1e-12), (n, metric)

        counts = [0] * 12
        for low_value, central_value in zip(low, center, strict=True):
            if central_value is not None:
                index = min(int(Decimal(str(central_value)) * 10), 9)
            else:
                index = 10 if low_value is not None else 11
            counts[index] += 1
        actual = [distribution.cell(r, col).value for r in range(5, 17)]
        assert actual == counts and sum(actual) == len(rows)


def test_portfolio_report_recomputed_from_output(ef028):
    ef028.provider["nation"] = {"status": "UNSUPPORTED"}
    ef028.write_json(ef028.provider_file, ef028.provider)
    ef028.book([case[0] for case in ROW_CASES])
    ef028.good(count=len(ROW_CASES))
    wb = load_workbook(ef028.report)
    try:
        assert set(wb.sheetnames) == {"Summary", "Horizons", "Distribution", "Notes"}
        for ws in wb:
            assert ws["A1"].value == LABEL
            assert ws["A2"].value == NOTE
            assert all(c.value is None for c in ws[3])
        charts = wb["Distribution"]._charts
        assert len(charts) == 1 and isinstance(charts[0], BarChart)
        assert charts[0].anchor._from.row >= 17
        rows = [r for r in ef028.product_rows() if r["EFR_DATA_KIND"].value is not None]
        _check_numeric_report(wb, rows, blank_count=0, repeated_ids=1, missing_ids=1)
    finally:
        wb.close()


def test_portfolio_a2_row_meanings_and_provider_spelling(ef028):
    ef028.book(
        [
            (" Same ", " ÕUNA MAAKOND ", None, None, None, 1),
            ("same", None, None, None, None, 2),
            (),
            ("SAME", None, None, None, None, 3),
            (" ", None, None, None, None, 4),
            (None, None, None, None, None, " "),
        ]
    )
    wb = load_workbook(ef028.source)
    try:
        wb.active["J12"].number_format = "0.00"
        wb.save(ef028.source)
    finally:
        wb.close()
    ef028.good(count=5)
    rows = ef028.product_rows()
    assert rows[0]["EFR_BASIS_AREA"].value == "Õuna maakond"
    assert rows[1]["EFR_BASIS_AREA"].value == "Estonia"
    assert all(c.value is None for c in rows[2].values())
    assert all(c.value is None for c in rows[-1].values())
    wb = load_workbook(ef028.output)
    try:
        assert wb.active["J12"].number_format == "0.00"
        assert wb.active["K1"].value == "EFR_BASIS"
    finally:
        wb.close()
    report = load_workbook(ef028.report)
    try:
        populated = [r for r in rows if r["EFR_DATA_KIND"].value is not None]
        _check_numeric_report(report, populated, blank_count=1, repeated_ids=2, missing_ids=2)
    finally:
        report.close()


def test_portfolio_a2_empty_span_reports_empty_statistics(ef028):
    ef028.book()
    ef028.good(count=0)
    report = load_workbook(ef028.report)
    try:
        h = report["Horizons"]
        for row in h.iter_rows(min_row=5, max_row=11, min_col=2, max_col=9, values_only=True):
            assert row == (0, None, None, 0, None, None, None, None)
        assert [report["Summary"].cell(i, 2).value for i in range(4, 18)] == [0] * 14
        assert all(
            value == 0
            for row in report["Distribution"].iter_rows(
                min_row=5, max_row=16, min_col=2, max_col=8, values_only=True
            )
            for value in row
        )
    finally:
        report.close()


def test_portfolio_a3_report_cell_types(ef028):
    provider_texts = ["=SyntheticPeril", "=SyntheticSource", "=SyntheticVersion"]
    ef028.provider.update(zip(("peril", "source", "model_version"), provider_texts, strict=True))
    ef028.write_json(ef028.provider_file, ef028.provider)
    ef028.book([("example", None, None, None, None, "=1+1")])
    ef028.good(count=1, warnings=(1,))
    report = load_workbook(ef028.report)
    try:
        for ws in report:
            for row in ws.iter_rows():
                for cell in row:
                    if cell.value is not None:
                        assert cell.data_type in ("s", "n"), (ws.title, cell.coordinate)
        summary = report["Summary"]
        texts = [summary.cell(row, 2) for row in (18, 19, 20)]
        assert [(c.value, c.data_type) for c in texts] == [(t, "s") for t in provider_texts]
        labels = [summary.cell(row, 1) for row in range(4, summary.max_row + 1)]
        warnings = [summary.cell(row, 2) for row in range(21, summary.max_row + 1)]
        assert warnings and all(c.data_type == "s" for c in labels + warnings)
        horizons, distribution = report["Horizons"], report["Distribution"]
        numbers = [summary.cell(row, 2) for row in range(4, 18)]
        numbers += [c for row in horizons.iter_rows(min_row=5, max_row=11) for c in row]
        numbers += [c for row in distribution.iter_rows(min_row=5, max_row=16) for c in row[1:]]
        numbers += list(distribution[4][1:])
        assert all(c.data_type == "n" for c in numbers if c.value is not None)
        headings = [ws[name] for ws in report for name in ("A1", "A2")]
        headings += [*horizons[4], distribution["A4"]]
        headings += [distribution.cell(row, 1) for row in range(5, 17)]
        assert all(c.data_type == "s" for c in headings)
    finally:
        report.close()
