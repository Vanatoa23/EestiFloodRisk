"""The report on a portfolio, built only from the saved output workbook."""

from array import array
from bisect import bisect_right
from collections import Counter
from io import BytesIO
from math import fsum
from statistics import median
from typing import NamedTuple

import openpyxl
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Font

from eestifloodrisk.portfolio import COLUMNS, LABEL, SIDES, YEARS, comparable
from eestifloodrisk.workbook import RefusalError, decoded, set_number, set_text

NOTE = "Average of row estimates. Not a portfolio loss, joint probability or risk rating."
COUNTED = {
    "EFR_BASIS": ("BUILDING", "MUNICIPALITY_AVERAGE", "COUNTY_AVERAGE", "NATIONAL_AVERAGE"),
    "EFR_STATUS": ("MODELLED", "BOUNDED", "UNSUPPORTED"),
    "EFR_SEGMENT": ("RESIDENTIAL", "COMMERCIAL", "UNKNOWN"),
}
BINS = [f"{n}-{n + 10}%" for n in range(0, 100, 10)]
EDGES = [n / 10 for n in range(1, 10)]  # a bin owns its lower edge
STATISTICS = (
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
NOTES = (
    "Everything in this report was calculated from the output workbook. Every probability in that "
    "workbook comes from an invented provider file.",
    "Each probability is the chance that floodwater reaches a building at least once within the "
    "given number of years.",
    "BUILDING: the provider has an entry for this building.",
    "MUNICIPALITY_AVERAGE, COUNTY_AVERAGE, NATIONAL_AVERAGE: the average over all buildings of "
    "that area. It describes a random building of the area, not the building in the row.",
    "LOCATION_CONFLICT: county, municipality and building contradict each other, so the national "
    "average was used.",
    "MODELLED: a low, a central and a high value. BOUNDED: only a low and a high value; the "
    "middle of the range is not an estimate. UNSUPPORTED: no value. Empty never means zero.",
    "The mean, median, lowest and highest central value cover MODELLED rows only. Compare the "
    "number of rows beside them.",
    "Rows count equally. Property values are not used. Neighbouring buildings can flood in the "
    "same event, so these averages say nothing about joint losses.",
    "Blank rows are counted once, in the Summary, and nowhere else. Repeated row ids: "
    "occurrences after the first one.",
    "At most 40,000 data rows and 2,000,000 cells. Many Excel features are refused, because "
    "they could not be kept.",
)


class Result(NamedTuple):
    rows: int
    blank: int
    repeated: int
    missing: int
    counts: dict  # column: Counter of its texts
    texts: tuple  # peril, source, model version
    values: dict  # (years, side): numbers
    bins: dict  # years: ten bins, range only, no supported value


def read_output(output: bytes, name: str, rows: range, width: int, id_column: int, provider):
    """Count and collect from the saved workbook. width is the number of original columns."""
    values = {(years, side): array("d") for years in YEARS for side in SIDES}
    bins = {years: [0] * 12 for years in YEARS}
    counts = {column: Counter() for column in COUNTED}
    ids = Counter()
    texts, blank = None, 0
    place = {column: width + number for number, column in enumerate(COLUMNS)}
    book = openpyxl.load_workbook(BytesIO(output), read_only=True)
    try:
        lines = ()
        if rows:
            lines = book[name].iter_rows(
                min_row=rows.start,
                max_row=rows.stop - 1,
                max_col=width + len(COLUMNS),
                values_only=True,
            )
        for line in lines:
            if all(value is None or value == "" for value in line[:width]):
                blank += 1
                continue
            ids[comparable(line[id_column - 1])] += 1
            for column, counter in counts.items():
                counter[line[place[column]]] += 1
            if texts is None:
                found = (line[place[c]] for c in ("EFR_PERIL", "EFR_SOURCE", "EFR_MODEL_VERSION"))
                texts = tuple(decoded(str(text)) for text in found)
            for years in YEARS:
                low, central, high = (line[place[f"EFR_P{years:02}_{side}"]] for side in SIDES)
                for side, value in zip(SIDES, (low, central, high), strict=True):
                    if value is not None:
                        if type(value) not in (int, float):
                            raise RefusalError("CHECK_FAILED")
                        values[years, side].append(value)
                if central is not None:
                    bins[years][bisect_right(EDGES, central)] += 1
                else:
                    bins[years][10 if low is not None else 11] += 1
    finally:
        book.close()
    missing = ids.pop("", 0)
    return Result(
        rows=len(rows) - blank,
        blank=blank,
        repeated=ids.total() - len(ids),
        missing=missing,
        counts=counts,
        texts=texts or (provider.peril, provider.source, provider.model_version),
        values=values,
        bins=bins,
    )


def _put(sheet, row: int, column: int, value, style: str = "") -> None:
    """A text, a number or, for None, nothing. Never a formula."""
    if value is None:
        return
    cell = sheet.cell(row, column)
    (set_text if isinstance(value, str) else set_number)(cell, value)
    if style == "bold":
        cell.font = Font(bold=True)
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    elif style == "text":
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    elif style:
        cell.number_format = style


def _statistics(result: Result, years: int) -> list:
    low, central, high = (result.values[years, side] for side in SIDES)

    def mean(numbers):
        return fsum(numbers) / len(numbers) if numbers else None

    spread = (median(central), min(central), max(central)) if central else (None,) * 3
    return [years, len(low), mean(low), mean(high), len(central), mean(central), *spread]


def _add_chart(sheet) -> None:
    chart = BarChart()
    chart.title = "Rows by central value, 30 years (synthetic)"
    chart.x_axis.title, chart.y_axis.title = "Central value", "Rows"
    chart.x_axis.delete = chart.y_axis.delete = False  # otherwise Excel hides both axes
    chart.y_axis.number_format = "0"
    chart.legend = None
    chart.width, chart.height, chart.gapWidth = 24, 11, 40
    column = 2 + YEARS.index(30)
    chart.add_data(Reference(sheet, min_col=column, min_row=5, max_row=16))
    chart.set_categories(Reference(sheet, min_col=1, min_row=5, max_row=16))
    sheet.add_chart(chart, "A19")


def build_report(result: Result, warnings: list) -> openpyxl.Workbook:
    book = openpyxl.Workbook()
    summary = book.active
    summary.title = "Summary"
    horizons, distribution, notes = map(book.create_sheet, ("Horizons", "Distribution", "Notes"))
    for sheet in book:
        _put(sheet, 1, 1, LABEL)
        _put(sheet, 2, 1, NOTE)
        for row in (1, 2):
            sheet.cell(row, 1).font = Font(bold=True)
        sheet.sheet_view.showGridLines = False

    counted = [
        (text, result.counts[column][text]) for column in COUNTED for text in COUNTED[column]
    ]
    lines = [
        ("Rows with data", result.rows),
        ("Blank rows", result.blank),
        ("Repeated row ids", result.repeated),
        ("Missing row ids", result.missing),
        *counted,
        *zip(("Peril", "Source", "Model version"), result.texts, strict=True),
        *(("Warning", text) for text in warnings),
    ]
    for row, (label, value) in enumerate(lines, 4):
        _put(summary, row, 1, label)
        _put(summary, row, 2, value)
        summary.cell(row, 2).alignment = Alignment(horizontal="left")
    summary.column_dimensions["A"].width = 26
    summary.column_dimensions["B"].width = 80

    for column, title in enumerate(STATISTICS, 1):
        _put(horizons, 4, column, title, "bold")
        horizons.column_dimensions[horizons.cell(4, column).column_letter].width = 13
    for row, years in enumerate(YEARS, 5):
        for column, value in enumerate(_statistics(result, years), 1):
            _put(horizons, row, column, value, "0" if column in (1, 2, 5) else "0.0%")

    for column, title in enumerate(("Central value", *YEARS), 1):
        _put(distribution, 4, column, title, "bold")
    for row, title in enumerate((*BINS, "Range only", "No supported value"), 5):
        _put(distribution, row, 1, title)
        for column, years in enumerate(YEARS, 2):
            _put(distribution, row, column, result.bins[years][row - 5])
    distribution.column_dimensions["A"].width = 20
    _add_chart(distribution)

    for row, text in enumerate(NOTES, 4):
        _put(notes, row, 1, text, "text")
    notes.column_dimensions["A"].width = 100
    return book
