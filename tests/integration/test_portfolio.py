"""Contract-level assertions through the installed console command."""

import json
import os
import re
import warnings
from copy import copy
from datetime import date
from zipfile import ZIP_STORED

import pytest
from openpyxl import load_workbook
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from openpyxl.chart import BarChart, Reference
from openpyxl.comments import Comment
from openpyxl.worksheet.formula import ArrayFormula, DataTableFormula

HORIZONS = (1, 3, 5, 10, 15, 20, 30)
LABEL = "SYNTHETIC - NOT A REAL ESTIMATE"
NOTE = "Average of row estimates. Not a portfolio loss, joint probability or risk rating."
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

SHEET_PART = "xl/worksheets/sheet1.xml"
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


def values(wb):
    return tuple(
        (ws.title, tuple(tuple(cell.value for cell in row) for row in ws)) for ws in wb.worksheets
    )


def compare_row(row, expected):
    basis, reason, status, segment, probabilities = expected
    assert row["EFR_BASIS"].value == basis
    assert row["EFR_BASIS_REASON"].value == reason
    assert row["EFR_STATUS"].value == status
    assert row["EFR_SEGMENT"].value == segment
    assert row["EFR_DATA_KIND"].value == LABEL
    assert row["EFR_SOURCE"].value == "=SyntheticSource"
    assert row["EFR_PERIL"].value == "@SyntheticPeril"
    assert row["EFR_MODEL_VERSION"].value == "+SyntheticVersion"
    for field in (
        "EFR_BASIS",
        "EFR_BASIS_REASON",
        "EFR_STATUS",
        "EFR_SEGMENT",
        "EFR_DATA_KIND",
        "EFR_SOURCE",
        "EFR_PERIL",
        "EFR_MODEL_VERSION",
    ):
        assert row[field].data_type == "s"
    for n in HORIZONS:
        for side, expected_value in zip(("LOW", "CENTRAL", "HIGH"), probabilities, strict=True):
            actual = row[f"EFR_P{n:02}_{side}"]
            if expected_value is None:
                assert actual.value is None
            else:
                assert actual.data_type == "n" and type(actual.value) in (int, float)
                assert actual.value == pytest.approx(expected_value, abs=1e-14)
                assert actual.number_format == "0.0%"


def test_portfolio_basis_reasons_and_unicode(ef028):
    rows = [row for row, _ in ROW_CASES]
    rows.insert(3, (None,) * 6)
    ef028.book(rows)
    ef028.good(count=len(ROW_CASES))
    output = ef028.product_rows()
    assert len(output) == len(rows)
    assert all(cell.value is None for cell in output.pop(3).values())
    for row, (_, expected) in zip(output, ROW_CASES, strict=True):
        compare_row(row, expected)
    workbook = load_workbook(ef028.output)
    try:
        assert [
            tuple(c.value for c in r[:6]) for r in workbook[ef028.sheet].iter_rows(min_row=2)
        ] == rows
    finally:
        workbook.close()


def test_portfolio_unsupported_has_no_numeric_values(ef028):
    ef028.book([("row", None, None, None, None, 11)])
    ef028.provider["nation"] = {"status": "UNSUPPORTED"}
    ef028.write_json(ef028.provider_file, ef028.provider)
    ef028.good(count=1)
    compare_row(
        ef028.product_rows()[0],
        (
            "NATIONAL_AVERAGE",
            "BUILDING_MISSING; MUNICIPALITY_MISSING; COUNTY_MISSING",
            "UNSUPPORTED",
            "UNKNOWN",
            (None, None, None),
        ),
    )


def serialize_value(cell):
    if isinstance(cell.value, ArrayFormula):
        return dict(cell.value)
    return cell.value


def assert_preserved(before, after):
    assert before.sheetnames == after.sheetnames
    assert before.security == after.security
    assert dict(before.defined_names) == dict(after.defined_names)
    for name in before.sheetnames:
        original, output = before[name], after[name]
        assert original.max_row == output.max_row
        assert original.sheet_state == output.sheet_state
        assert original.freeze_panes == output.freeze_panes
        assert original.merged_cells == output.merged_cells
        assert original.auto_filter == output.auto_filter
        assert original.protection == output.protection
        assert original.page_setup == output.page_setup
        assert original.print_options == output.print_options
        assert original.data_validations == output.data_validations
        assert list(original.conditional_formatting) == list(output.conditional_formatting)
        for key in original.conditional_formatting:
            assert original.conditional_formatting[key] == output.conditional_formatting[key]
        assert set(original.tables) == set(output.tables)
        for key in original.tables:
            assert original.tables[key] == output.tables[key]
        for attr in ("row_dimensions", "column_dimensions"):
            old, new = getattr(original, attr), getattr(output, attr)
            assert set(old) <= set(new)
            for key, dimension in old.items():
                assert dict(dimension) == dict(new[key])
        for row in original:
            for a in row:
                b = output[a.coordinate]
                assert (serialize_value(a), a.data_type, a.number_format) == (
                    serialize_value(b),
                    b.data_type,
                    b.number_format,
                ), (name, a.coordinate)
                assert a.font == copy(b.font)
                assert a.fill == copy(b.fill)
                assert a.hyperlink == b.hyperlink


def test_portfolio_preservation_and_recalc(ef028):
    ef028.book([case[0] for case in ROW_CASES[:3]], features=True)
    ef028.rewrite(
        SHEET_PART,
        lambda data: re.sub(
            rb"SUM\(F2:F4\)</f><v(?:\s*/>|></v>)", b"SUM(F2:F4)</f><v>24</v>", data, count=1
        ),
    )
    before = load_workbook(ef028.source)
    cached = load_workbook(ef028.source, data_only=True)
    assert cached[ef028.sheet]["G5"].value == 24
    res = ef028.good(warnings=(1,))
    after = load_workbook(ef028.output)
    cached_out = load_workbook(ef028.output, data_only=True)
    try:
        assert_preserved(before, after)
        target = after[ef028.sheet]
        assert target["H1"].value == COLUMNS[0]
        label_col = 8 + COLUMNS.index("EFR_DATA_KIND")
        assert [target.cell(row, label_col).value for row in (2, 3, 4)] == [LABEL] * 3
        assert after.calculation.fullCalcOnLoad is True or after.calculation.forceFullCalc is True
        assert cached_out[ef028.sheet]["G5"].value is None
        report = load_workbook(ef028.report)
        try:
            formula_text = " ".join(
                str(cell.value).casefold()
                for row in report["Summary"]
                for cell in row
                if isinstance(cell.value, str)
            )
            assert "formula" in res.stdout.casefold() and "formula" in formula_text
        finally:
            report.close()
    finally:
        for workbook in (before, cached, after, cached_out):
            workbook.close()


def test_portfolio_repeat_identical_semantics(ef028):
    ef028.book([case[0] for case in ROW_CASES])
    first = ef028.good(count=len(ROW_CASES))

    def read_pair():
        with_workbooks = [load_workbook(p) for p in (ef028.output, ef028.report)]
        try:
            return tuple(values(wb) for wb in with_workbooks)
        finally:
            for workbook in with_workbooks:
                workbook.close()

    expected = read_pair()
    ef028.output.unlink()
    ef028.report.unlink()
    second = ef028.good(count=len(ROW_CASES))
    assert (first.stdout, first.stderr) == (second.stdout, second.stderr)
    assert read_pair() == expected


def test_portfolio_example_and_round_trip(ef028):
    example = ef028.path / "example"
    result = ef028.run("portfolio-example", "--out-dir", example)
    assert result.returncode == 0, (result.returncode, result.stderr)
    assert sorted(p.name for p in example.iterdir()) == [
        "map.json",
        "portfolio.xlsx",
        "provider.json",
    ]
    saved = {p: p.read_bytes() for p in example.iterdir()}
    result = ef028.run("portfolio-example", "--out-dir", example)
    assert result.returncode == 2
    assert all(p.read_bytes() == data for p, data in saved.items())
    provider = json.loads((example / "provider.json").read_text(encoding="utf-8"))
    assert provider["data_kind"] == "SYNTHETIC"
    wb = load_workbook(example / "portfolio.xlsx")
    try:
        candidates = [ws for ws in wb.worksheets if ws.max_row >= 11]
        assert candidates
        ws = candidates[0]
        assert any(c.data_type == "f" for row in ws for c in row)
        assert any(
            any(ch in "ÕÄÖÜõäöü" for ch in c.value)
            for row in ws
            for c in row
            if isinstance(c.value, str)
        )
        result = ef028.run(
            *ef028.args(
                input=example / "portfolio.xlsx",
                sheet=ws.title,
                map=example / "map.json",
                provider=example / "provider.json",
            )
        )
        assert result.returncode == 0, (result.returncode, result.stderr)
        enriched = load_workbook(ef028.output)
        try:
            rows = list(enriched[ws.title].values)
            mapping = json.loads((example / "map.json").read_text(encoding="utf-8"))
            headers = rows[mapping["header_row"] - 1]
            data = rows[mapping["header_row"] :]
            assert len(data) >= 10 and any(all(x is None for x in r) for r in data)
            for column, wanted in {
                "EFR_BASIS": {
                    "BUILDING",
                    "MUNICIPALITY_AVERAGE",
                    "COUNTY_AVERAGE",
                    "NATIONAL_AVERAGE",
                },
                "EFR_STATUS": {"MODELLED", "BOUNDED"},
            }.items():
                assert wanted <= {r[headers.index(column)] for r in data}
            reasons = [str(r[headers.index("EFR_BASIS_REASON")]) for r in data]
            assert "LOCATION_CONFLICT" in reasons
            assert any("BUILDING_UNSUPPORTED" in r for r in reasons)
        finally:
            enriched.close()
    finally:
        wb.close()


def test_portfolio_usage_precedes_files(ef028):
    ef028.bad(
        "USAGE",
        argv=("portfolio", "--unknown-SyntheticPrivateFlag"),
        private=("SyntheticPrivateFlag",),
    )


@pytest.mark.parametrize(
    "kind",
    [
        "existing-output",
        "existing-report",
        "same",
        "input-alias",
        "missing-input",
        "missing-parent",
        "directory-input",
        "url-path",
        "device-path",
        "unc-path",
    ],
)
def test_portfolio_path(ef028, kind):
    overrides = {}
    fault = ""
    if kind == "existing-output":
        ef028.output.write_bytes(b"synthetic sentinel output")
    elif kind == "existing-report":
        ef028.report.write_bytes(b"synthetic sentinel report")
    elif kind == "same":
        overrides["report"] = ef028.output
    elif kind == "input-alias":
        overrides["out"] = ef028.source
    elif kind == "missing-input":
        overrides["input"] = ef028.path / "SyntheticPrivateMissing.xlsx"
    elif kind == "missing-parent":
        overrides["report"] = ef028.path / "SyntheticPrivateMissing" / "report.xlsx"
    elif kind == "directory-input":
        overrides["input"] = ef028.path
    else:
        fault = _PATH_PROBE
        overrides["input"] = {
            "url-path": "https://synthetic.invalid/eestifloodrisk-path-marker.xlsx",
            "device-path": chr(92) * 2 + chr(92).join((".", "eestifloodrisk-path-marker")),
            "unc-path": chr(92) * 2
            + chr(92).join(("eestifloodrisk-path-marker.invalid", "share", "input.xlsx")),
        }[kind]
    ef028.bad(
        "PATH",
        argv=ef028.args(**overrides),
        private=("SyntheticPrivateMissing", "synthetic.invalid", "eestifloodrisk-path-marker"),
        fault=fault,
    )
    assert not (ef028.harness / "audit.txt.path").exists()


def test_portfolio_cannot_read_regular_file(ef028):
    if os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0):
        pytest.skip("Requires enforceable POSIX file mode")
    # Keep snapshot readable to pytest and drop access only inside the command process.
    fault = """
_input = os.environ["EF028_TEST_IN"]
_mode = os.stat(_input).st_mode & 0o7777
os.chmod(_input, 0)
atexit.register(os.chmod, _input, _mode)
try:
    os.close(os.open(_input, os.O_RDONLY))
except PermissionError:
    pass
else:
    os.chmod(_input, _mode)
    os.write(2, b"EF-028 fixture error: the input is still readable after mode 0\\n")
    os._exit(3)
"""
    ef028.bad("INPUT_READ", fault=fault, private=("SyntheticPrivateFault",))


@pytest.mark.parametrize("kind", ["nonzip", "malformed-xml", "invalid-utf8"])
def test_portfolio_input_format(ef028, kind):
    if kind == "nonzip":
        ef028.source.write_bytes(b"invented bytes with no workbook structure")
    elif kind == "malformed-xml":
        ef028.rewrite(SHEET_PART, lambda _: b"<synthetic-unclosed>")
    else:
        ef028.rewrite(SHEET_PART, lambda _: b"<worksheet>\xff</worksheet>")
    ef028.bad("INPUT_FORMAT", private=("synthetic-unclosed",))


@pytest.mark.parametrize(
    "variant",
    [
        "missing",
        "extra",
        "type",
        "version",
        "header-low",
        "header-high",
        "null-id",
        "invalid-segment",
        "duplicate-json",
        "bom",
        "nan",
        "infinity",
    ],
)
def test_portfolio_map_invalid(ef028, variant):
    mapping = ef028.mapping
    if variant in ("duplicate-json", "bom", "nan", "infinity"):
        text = json.dumps(mapping)
        text = {
            "duplicate-json": '{"map_version":1,' + text[1:],
            "bom": "\ufeff" + text,
            "nan": text.replace('"map_version": 1', '"map_version": NaN'),
            "infinity": text.replace('"map_version": 1', '"map_version": Infinity'),
        }[variant]
        ef028.map_file.write_text(text, encoding="utf-8")
    else:
        if variant == "missing":
            mapping.pop("county")
        elif variant == "extra":
            mapping["SyntheticPrivateExtra"] = "unused"
        else:
            field, value = {
                "type": ("header_row", True),
                "version": ("map_version", 2),
                "header-low": ("header_row", 0),
                "header-high": ("header_row", 101),
                "null-id": ("row_id", None),
                "invalid-segment": ("segment_values", {"r": "UNKNOWN"}),
            }[variant]
            mapping[field] = value
        ef028.write_json(ef028.map_file, mapping)
    ef028.bad("MAP_INVALID", private=("SyntheticPrivateExtra",))


@pytest.mark.parametrize(
    "variant",
    [
        "missing-nation",
        "non-synthetic",
        "empty-source",
        "long-model",
        "extra",
        "unknown-status",
        "length-6",
        "length-8",
        "negative",
        "above-1",
        "central-below-low",
        "central-above-high",
        "bounded-inverted",
        "decreasing-low",
        "decreasing-central",
        "decreasing-high",
        "boolean",
        "string",
        "bounded-central",
        "unsupported-value",
        "normalized-duplicate",
    ],
)
def test_portfolio_provider_invalid_even_when_entry_unused(ef028, variant):
    provider = ef028.provider
    entry = {
        "status": "MODELLED",
        "county": "Õuna maakond",
        "municipality": "Põdra linn",
        "low": [0.2] * 7,
        "central": [0.4] * 7,
        "high": [0.6] * 7,
    }
    provider["buildings"]["SyntheticPrivateUnused"] = entry
    if variant == "missing-nation":
        provider.pop("nation")
    elif variant == "normalized-duplicate":
        provider["counties"]["  O\u0303UNA  MAAKOND "] = {"status": "UNSUPPORTED"}
    elif variant in ("non-synthetic", "empty-source", "long-model", "extra"):
        key, val = {
            "non-synthetic": ("data_kind", "REAL"),
            "empty-source": ("source", ""),
            "long-model": ("model_version", "a" * 201),
            "extra": ("SyntheticPrivateExtra", 1),
        }[variant]
        provider[key] = val
    elif variant in ("unknown-status", "bounded-central", "unsupported-value"):
        entry["status"] = {
            "unknown-status": "UNKNOWN",
            "bounded-central": "BOUNDED",
            "unsupported-value": "UNSUPPORTED",
        }[variant]
    elif variant == "bounded-inverted":
        entry.update(status="BOUNDED", high=[0.1] * 7)
        entry.pop("central")
    else:
        field, sequence = {
            "length-6": ("low", [0.2] * 6),
            "length-8": ("high", [0.6] * 8),
            "negative": ("low", [-0.01] * 7),
            "above-1": ("high", [1.01] * 7),
            "central-below-low": ("central", [0.19] * 7),
            "central-above-high": ("central", [0.61] * 7),
            "decreasing-low": ("low", [0.2] * 6 + [0.19]),
            "decreasing-central": ("central", [0.4] * 6 + [0.39]),
            "decreasing-high": ("high", [0.6] * 6 + [0.59]),
            "boolean": ("low", [False] * 7),
            "string": ("low", ["0.2"] * 7),
        }[variant]
        entry[field] = sequence
    ef028.write_json(ef028.provider_file, provider)
    ef028.bad("PROVIDER_INVALID", private=("SyntheticPrivateUnused", "SyntheticPrivateExtra"))


def test_portfolio_sheet_and_precedence(ef028):
    args = ef028.args(sheet="SyntheticPrivateMissingSheet")
    ef028.bad("SHEET", argv=args, private=("SyntheticPrivateMissingSheet",))
    ef028.provider_file.write_text("{}", encoding="utf-8")
    ef028.bad("PROVIDER_INVALID", argv=args, private=("SyntheticPrivateMissingSheet",))
    ef028.map_file.write_text("{}", encoding="utf-8")
    ef028.bad("MAP_INVALID", argv=args, private=("SyntheticPrivateMissingSheet",))


@pytest.mark.parametrize("part", ["duplicate", "reserved", "missing", "too-far"])
def test_portfolio_columns(ef028, part):
    wb = load_workbook(ef028.source)
    ws = wb[ef028.sheet]
    if part == "duplicate":
        ws["F1"] = ws["A1"].value
    elif part == "reserved":
        ws["F1"] = "EFR_SyntheticPrivateHeader"
    elif part == "missing":
        ws["D1"] = "SyntheticPrivateOtherHeader"
    else:
        ws["XFD2"] = 1
    wb.save(ef028.source)
    wb.close()
    ef028.bad("COLUMNS", private=("SyntheticPrivateHeader", "SyntheticPrivateOtherHeader"))


@pytest.mark.parametrize(
    "value", ["=SyntheticPrivateFormula()", "#DIV/0!", date(2021, 2, 3), "merged"]
)
def test_portfolio_mapped_cells(ef028, value):
    wb = load_workbook(ef028.source)
    ws = wb[ef028.sheet]
    if value == "merged":
        ws.merge_cells("D2:E2")
    else:
        ws["D2"] = value
    wb.save(ef028.source)
    wb.close()
    ef028.bad("MAPPED_CELLS", private=("SyntheticPrivateFormula", "#DIV/0!"))


_ROLLBACK = """
targets = {os.environ["EF028_TEST_REPORT"], os.environ["EF028_TEST_OUT"]}
def fail_publish(name):
    original = getattr(os, name)
    def replace(src, dst, *args, **kwargs):
        if os.path.abspath(os.fsdecode(dst)) in targets and any(os.path.isfile(p) for p in targets):
            if not os.path.isfile(dst):
                with open(marker + ".fault", "a", encoding="ascii") as f:
                    f.write("second publication reached\\n")
            raise PermissionError("SyntheticPrivateSecondMove")
        return original(src, dst, *args, **kwargs)
    setattr(os, name, replace)
for name in (("rename",) if os.name == "nt" else ("link",)):
    fail_publish(name)
"""


def test_portfolio_second_move_rolls_back(ef028):
    ef028.bad("WRITE", fault=_ROLLBACK, private=("SyntheticPrivateSecondMove",))
    assert (ef028.harness / "audit.txt.fault").read_text(encoding="ascii").splitlines() == [
        "second publication reached"
    ]


def _existing_sheet_feature(ef028, kind):
    wb = load_workbook(ef028.source)
    ws = wb[ef028.sheet]
    if kind == "comment":
        ws["F2"].comment = Comment("SyntheticPrivateComment", "Synthetic")
    elif kind == "chart":
        chart = BarChart()
        chart.add_data(Reference(ws, min_col=6, min_row=2, max_row=2))
        ws.add_chart(chart, "H1")
    elif kind == "chartsheet":
        chart = BarChart()
        chart.add_data(Reference(ws, min_col=6, min_row=2, max_row=2))
        wb.create_chartsheet("SyntheticPrivateChartSheet").add_chart(chart)
    elif kind == "rich-text":
        ws["F2"] = CellRichText("one", TextBlock(InlineFont(b=True), "two"))
    elif kind == "data-table":
        ws["G2"] = DataTableFormula(ref="G2:G3", r1="F2")
    wb.save(ef028.source)
    wb.close()


@pytest.mark.parametrize("kind", ["comment", "chart", "chartsheet", "rich-text", "data-table"])
def test_portfolio_unsupported_openpyxl_feature(ef028, kind):
    _existing_sheet_feature(ef028, kind)
    ef028.bad(
        "INPUT_FEATURE",
        private=("SyntheticPrivateComment", "SyntheticPrivateChartSheet"),
    )


# Recognizable inert package parts. Each adds a relationship and a content-type override,
# so a scanner cannot pass merely by ignoring loose ZIP members.
PACKAGE_FEATURES = {
    "macro": (
        "xl/vbaProject.bin",
        "vbaProject",
        "application/vnd.ms-office.vbaProject",
    ),
    "drawing": (
        "xl/drawings/drawing1.xml",
        "drawing",
        "application/vnd.openxmlformats-officedocument.drawing+xml",
    ),
    "image": ("xl/media/image1.png", "image", "image/png"),
    "pivot": (
        "xl/pivotTables/pivotTable1.xml",
        "pivotTable",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.pivotTable+xml",
    ),
    "slicer": (
        "xl/slicers/slicer1.xml",
        "slicer",
        "application/vnd.ms-excel.slicer+xml",
    ),
    "threaded-comment": (
        "xl/threadedComments/threadedComment1.xml",
        "threadedComment",
        "application/vnd.ms-excel.threadedcomments+xml",
    ),
    "external-link": (
        "xl/externalLinks/externalLink1.xml",
        "externalLink",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.externalLink+xml",
    ),
    "connection": (
        "xl/connections.xml",
        "connections",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.connections+xml",
    ),
    "embedded-object": (
        "xl/embeddings/object1.bin",
        "oleObject",
        "application/vnd.openxmlformats-officedocument.oleObject",
    ),
    "custom-xml": ("customXml/item1.xml", "customXml", "application/xml"),
    "sensitivity-label": (
        "docMetadata/LabelInfo.xml",
        "classificationlabels",
        "application/vnd.ms-office.classificationlabels+xml",
    ),
    "dynamic-array": (
        "xl/metadata.xml",
        "sheetMetadata",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheetMetadata+xml",
    ),
    "form-control": (
        "xl/ctrlProps/ctrlProp1.xml",
        "ctrlProp",
        "application/vnd.ms-excel.controlproperties+xml",
    ),
    "digital-signature": (
        "_xmlsignatures/sig1.xml",
        "digital-signature/signature",
        "application/vnd.openxmlformats-package.digital-signature-xmlsignature+xml",
    ),
    "unknown": ("xl/synthetic/extra.xml", "syntheticPrivateTest", "application/xml"),
}


@pytest.mark.parametrize("kind", PACKAGE_FEATURES)
def test_portfolio_refuses_outside_allowlist(ef028, kind):
    member, relation, mime = PACKAGE_FEATURES[kind]
    # Package marker uses no executable macro, object, external reference, or signature.
    placeholder = b"<synthetic/>" if member.endswith(".xml") else b"inert fixture"
    ef028.rewrite(
        "[Content_Types].xml",
        lambda data: data.replace(
            b"</Types>",
            f'<Override PartName="/{member}" ContentType="{mime}"/></Types>'.encode(),
        ),
        extras=[(member, placeholder)],
    )
    ef028.rewrite(
        "xl/_rels/workbook.xml.rels",
        lambda data: data.replace(
            b"</Relationships>",
            (
                f'<Relationship Id="rId900" Target="/{member}" '
                f'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/{relation}"/>'
                "</Relationships>"
            ).encode(),
        ),
    )
    ef028.bad("INPUT_FEATURE")


@pytest.mark.parametrize("feature", ["sparkline", "extended-validation", "extended-formatting"])
def test_portfolio_refuses_sheet_extensions(ef028, feature):
    extension = (
        '<extLst><ext uri="{44444444-0000-0000-0000-000000000001}">'
        f'<synthetic:{feature} xmlns:synthetic="urn:invented:ef028" />'
        "</ext></extLst></worksheet>"
    )
    ef028.rewrite(SHEET_PART, lambda data: data.replace(b"</worksheet>", extension.encode()))
    ef028.bad("INPUT_FEATURE")


def _pad_json(path, size):
    content = path.read_bytes()
    assert len(content) <= size
    path.write_bytes(content + b" " * (size - len(content)))


@pytest.mark.parametrize(("which", "limit"), [("map_file", 65536), ("provider_file", 20_000_000)])
@pytest.mark.parametrize("over", [0, 1])
def test_portfolio_json_byte_boundary(ef028, which, limit, over):
    _pad_json(getattr(ef028, which), limit + over)
    if over:
        ef028.bad("INPUT_LIMIT")
    else:
        ef028.good(count=1)


@pytest.mark.parametrize("over", [0, 1])
def test_portfolio_input_byte_boundary(ef028, over):
    ef028.rewrite(None, lambda data: data, compress=ZIP_STORED)
    filler = 20_000_000 + over - ef028.source.stat().st_size
    ef028.rewrite(SHEET_PART, lambda data: data + b" " * filler, compress=ZIP_STORED)
    assert ef028.source.stat().st_size == 20_000_000 + over
    if over:
        ef028.bad("INPUT_LIMIT")
    else:
        ef028.good(count=1)


@pytest.mark.parametrize("over", [0, 1])
def test_portfolio_zip_member_boundary(ef028, over):
    from zipfile import ZipFile

    wb = load_workbook(ef028.source)
    with ZipFile(ef028.source) as z:
        count = len(z.infolist())
    for i in range(1000 + over - count):
        ws = wb.create_sheet(f"Inventory {i}")
        ws["A1"] = "Synthetic"
    wb.save(ef028.source)
    wb.close()
    with ZipFile(ef028.source) as z:
        assert len(z.infolist()) == 1000 + over
    if over:
        ef028.bad("INPUT_LIMIT", timeout=240)
    else:
        ef028.good(count=1, timeout=240)


def test_portfolio_zip_duplicate_member(ef028):
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="Duplicate name:", category=UserWarning)
        ef028.rewrite(None, lambda data: data, extras=[(SHEET_PART, b"<worksheet/>")])
    ef028.bad("INPUT_FORMAT")


def _output_only_fault(old, new):
    # Modify a saved workbook once, before the product can reopen it. The fixture
    # input comes from a different process and is never touched by this injection.
    return f"""
from openpyxl import load_workbook
from openpyxl.workbook.workbook import Workbook
_original_save = Workbook.save
_done = False

def damaged_save(self, target):
    global _done
    result = _original_save(self, target)
    rows = self.active.iter_rows(min_row=1, max_row=2)
    if not _done and any(c.value == {old!r} for row in rows for c in row):
        _done = True
        if hasattr(target, "seek"):
            target.seek(0)
            edited = load_workbook(target)
            target.seek(0)
            target.truncate()
        else:
            from io import BytesIO
            with open(target, "rb") as f:
                edited = load_workbook(BytesIO(f.read()))
        rows = edited.active.iter_rows(min_row=1, max_row=2)
        cell = next(c for row in rows for c in row if c.value == {old!r})
        cell.value = {new!r}
        _original_save(edited, target)
        edited.close()
        if hasattr(target, "seek"):
            target.seek(0)
        with open(marker + ".fault", "a", encoding="ascii") as f:
            f.write("saved workbook modified\\n")
    return result

Workbook.save = damaged_save
"""


def test_portfolio_failed_original_preservation_check_publishes_neither(ef028):
    fault = _output_only_fault("SyntheticPrivateID", "SyntheticPrivateChanged")
    ef028.bad(
        "CHECK_FAILED",
        fault=fault,
        private=("SyntheticPrivateID", "SyntheticPrivateChanged"),
    )
    assert (ef028.harness / "audit.txt.fault").read_text(
        encoding="ascii"
    ).strip() == "saved workbook modified"


def test_portfolio_header_row_100_and_optional_columns(ef028):
    wb = load_workbook(ef028.source)
    ws = wb[ef028.sheet]
    ws.insert_rows(1, amount=99)
    ws["A1"] = "Synthetic preamble"
    wb.save(ef028.source)
    wb.close()
    ef028.mapping.update(
        header_row=100, county=None, municipality=None, building_key=None, segment=None
    )
    ef028.write_json(ef028.map_file, ef028.mapping)
    ef028.good(count=1)
    wb = load_workbook(ef028.output)
    try:
        ws = wb[ef028.sheet]
        assert ws["A1"].value == "Synthetic preamble"
        assert ws["G100"].value == COLUMNS[0]
        assert ws["G101"].value == "NATIONAL_AVERAGE"
    finally:
        wb.close()


@pytest.mark.parametrize("kind", ["bom", "duplicate-root", "duplicate-entry", "nan", "infinity"])
def test_portfolio_rejects_non_strict_provider_json(ef028, kind):
    text = json.dumps(ef028.provider, ensure_ascii=False)
    invalid = {
        "bom": "\ufeff" + text,
        "duplicate-root": '{"provider_version": 1, ' + text[1:],
        "duplicate-entry": text.replace(
            '"status": "MODELLED"', '"status": "MODELLED", "status": "MODELLED"', 1
        ),
        "nan": text.replace("0.05", "NaN", 1),
        "infinity": text.replace("0.05", "Infinity", 1),
    }[kind]
    assert invalid != text
    ef028.provider_file.write_text(invalid, encoding="utf-8")
    ef028.bad("PROVIDER_INVALID")


_SOURCE_TRACE = """
def trace_source(event, args):
    if event != "open" or not isinstance(args[0], (str, bytes)):
        return
    if os.path.basename(os.fsdecode(args[0])) == os.path.basename(os.environ["EF028_TEST_IN"]):
        with open(marker + ".source-reads", "a", encoding="ascii") as trace:
            trace.write("opened\\n")

sys.addaudithook(trace_source)
"""


def test_portfolio_reads_input_workbook_once(ef028):
    ef028.good(count=1, fault=_SOURCE_TRACE)
    trace = ef028.harness / "audit.txt.source-reads"
    assert trace.read_text(encoding="ascii").splitlines() == ["opened"]


_OPENPYXL_PROBE = """
def note_workbook_open(frame, event, _args):
    if event == "call" and frame.f_globals.get("__name__") == "openpyxl.reader.excel":
        if frame.f_code.co_name in {"load_workbook", "_validate_archive"}:
            with open(marker + ".reader", "a", encoding="ascii") as trace:
                trace.write("reader reached\\n")

sys.setprofile(note_workbook_open)
"""


def test_portfolio_checks_xml_before_openpyxl_reads_workbook(ef028):
    ef028.rewrite(SHEET_PART, lambda _: b"<synthetic-unclosed>")
    ef028.bad("INPUT_FORMAT", fault=_OPENPYXL_PROBE, private=("synthetic-unclosed",))
    assert not (ef028.harness / "audit.txt.reader").exists()


_PATH_PROBE = """
import builtins
import io

def watch_path(op):
    def checked(path, *args, **kwargs):
        if not isinstance(path, int) and "eestifloodrisk-path-marker" in os.fsdecode(path):
            with open(marker + ".path", "a", encoding="ascii") as trace:
                trace.write("path reached filesystem\\n")
            raise OSError("SyntheticPrivatePathProbe")
        return op(path, *args, **kwargs)
    return checked

for method in ("open", "stat", "lstat", "readlink"):
    setattr(os, method, watch_path(getattr(os, method)))
builtins.open = watch_path(builtins.open)
io.open = watch_path(io.open)
"""


@pytest.mark.parametrize(
    ("field", "path"),
    [
        ("input", "/vsizip/eestifloodrisk-path-marker.xlsx"),
        ("input", "eestifloodrisk-path-marker.xlsx" + "/a" * 512),
        ("map", "eestifloodrisk-path-marker\x1f.json"),
        ("provider", "eestifloodrisk-path-marker.json:extra"),
        ("out", "local://eestifloodrisk-path-marker.xlsx"),
        ("report", chr(92) * 2 + chr(92).join((".", "eestifloodrisk-path-marker.xlsx"))),
    ],
)
def test_portfolio_a12_text_rejected_before_filesystem(ef028, field, path):
    ef028.bad(
        "PATH",
        argv=ef028.args(**{field: path}),
        fault=_PATH_PROBE,
        private=("eestifloodrisk-path-marker", "SyntheticPrivatePathProbe"),
    )
    assert not (ef028.harness / "audit.txt.path").exists()


def test_portfolio_preserves_distinct_fraction_for_each_horizon(ef028):
    entry = ef028.provider["buildings"]["81"]
    entry.update(
        low=[n / 512 for n in range(1, 8)],
        central=[n / 256 for n in range(11, 18)],
        high=[n / 128 for n in range(21, 28)],
    )
    ef028.write_json(ef028.provider_file, ef028.provider)
    ef028.good(count=1)
    (row,) = ef028.product_rows()
    for i, horizon in enumerate(HORIZONS):
        for suffix, want in (
            ("LOW", (i + 1) / 512),
            ("CENTRAL", (i + 11) / 256),
            ("HIGH", (i + 21) / 128),
        ):
            cell = row[f"EFR_P{horizon:02}_{suffix}"]
            assert (cell.value, cell.data_type, cell.number_format) == (want, "n", "0.0%")


def test_portfolio_report_and_stdout_warn_when_ignored_errors_are_removed(ef028):
    extension = b'<ignoredErrors><ignoredError sqref="A2" numberStoredAsText="1"/></ignoredErrors>'
    ef028.rewrite(
        SHEET_PART, lambda data: data.replace(b"</worksheet>", extension + b"</worksheet>")
    )
    ef028.good(count=1, warnings=(2,))
    from zipfile import ZipFile

    with ZipFile(ef028.output) as z:
        assert b"ignoredErrors" not in z.read(SHEET_PART)
    report = load_workbook(ef028.report)
    try:
        text = " ".join(
            cell.value.casefold()
            for row in report["Summary"]
            for cell in row
            if isinstance(cell.value, str)
        )
        assert "helper parts that excel can rebuild were dropped." in text
    finally:
        report.close()


@pytest.mark.parametrize("row_positions", [b'r="1"', b'r="0"'])
def test_portfolio_a2_refuses_backward_or_repeated_row(ef028, row_positions):
    ef028.rewrite(
        SHEET_PART, lambda data: data.replace(b'<row r="2">', b"<row " + row_positions + b">")
    )
    ef028.bad("INPUT_FORMAT")


def test_portfolio_a2_records_whole_row_formula_warning(ef028):
    ef028.book([("example", None, None, None, None, "=COUNTA(2:2)")])
    ef028.good(count=1, warnings=(1, 4))


def test_portfolio_a2_stdout_failure_removes_both_outputs(ef028):
    fault = """
class FailedStdout:
    def __getattr__(self, name):
        return getattr(original_stdout, name)

    def write(self, text):
        with open(marker + ".stdout", "w", encoding="ascii") as handle:
            handle.write("reached")
        raise BrokenPipeError("SyntheticPrivateStdout")

original_stdout = sys.stdout
sys.stdout = FailedStdout()
"""
    ef028.bad("WRITE", fault=fault, private=("SyntheticPrivateStdout",))
    assert (ef028.harness / "audit.txt.stdout").read_text(encoding="ascii") == "reached"


@pytest.mark.parametrize("bad_map", [False, True])
def test_portfolio_a2_row_limit_precedes_load_and_follows_map(ef028, bad_map):
    wb = load_workbook(ef028.source)
    try:
        wb.active["A40002"] = "Synthetic end of data span"
        wb.save(ef028.source)
    finally:
        wb.close()
    if bad_map:
        ef028.map_file.write_text("{}", encoding="utf-8")
    ef028.bad("MAP_INVALID" if bad_map else "INPUT_LIMIT", fault=_OPENPYXL_PROBE)
    assert not (ef028.harness / "audit.txt.reader").exists()


def test_portfolio_a2_ignores_declared_sheet_dimension(ef028):
    ef028.rewrite(
        SHEET_PART,
        lambda data: re.sub(
            rb'<dimension ref="[^"]+"\s*/>', b'<dimension ref="A1:XFD1048576"/>', data, count=1
        ),
    )
    ef028.good(count=1)


def test_portfolio_a2_high_precision_warning(ef028):
    def make_high_precision(xml):
        changed, count = re.subn(
            rb'(<c r="F2"[^>]*><v>)7(</v>)',
            rb"\g<1>0.1234567890123456789\2",
            xml,
            count=1,
        )
        assert count == 1
        return changed

    ef028.rewrite(SHEET_PART, make_high_precision)
    ef028.good(count=1, warnings=(3,))


def test_portfolio_a2_rejects_plain_doctype(ef028):
    ef028.rewrite(SHEET_PART, lambda data: b"<!DOCTYPE worksheet>" + data)
    ef028.bad("INPUT_FORMAT")
