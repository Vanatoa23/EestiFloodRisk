"""EF-028 process and synthetic fixture helpers."""

import copy
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from types import SimpleNamespace
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

HEADERS = (
    "Synthetic ID",
    "County tag",
    "City tag",
    "Building tag",
    "Segment tag",
    "Memo",
)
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
SUCCESS = "Wrote the workbook and the report. Synthetic data only."
ERROR_MESSAGES = {
    "CODE": "MESSAGE",
    "USAGE": "The command line is not valid. See --help.",
    "PATH": "A file path is not allowed, or an output already exists.",
    "INPUT_READ": "An input file cannot be read.",
    "INPUT_LIMIT": "An input is larger than this version allows.",
    "INPUT_FORMAT": "The portfolio is not a plain, unencrypted .xlsx file.",
    "MAP_INVALID": "The column map is not complete and exact.",
    "PROVIDER_INVALID": "The provider file is not complete and exact.",
    "INPUT_FEATURE": "The workbook uses an Excel feature that this version cannot keep.",
    "SHEET": "The sheet is not in the workbook.",
    "COLUMNS": "The columns do not match the map, or there is no room for new ones.",
    "MAPPED_CELLS": "A mapped column holds a formula, an error, a date or merged cells.",
    "CHECK_FAILED": "The new workbook did not match the original, so nothing was written.",
    "WRITE": "The output could not be written.",
    "INTERNAL": "The program failed.",
}
WARNING_TEXTS = [
    "Saved formula results were removed. Excel calculates them again on opening.",
    "Helper parts that Excel can rebuild were dropped.",
    "Numbers with more than 17 significant digits were rounded.",
    "Formulas that refer to whole rows now include the added columns.",
]
MAP = {
    "map_version": 1,
    "header_row": 1,
    "row_id": HEADERS[0],
    "county": HEADERS[1],
    "municipality": HEADERS[2],
    "building_key": HEADERS[3],
    "segment": HEADERS[4],
    "segment_values": {"Elamu": "RESIDENTIAL", "Äri": "COMMERCIAL"},
}


def _entry(status, low, high, central=None, **location):
    value = {"status": status, **location}
    if status != "UNSUPPORTED":
        value.update(low=[low] * 7, high=[high] * 7)
    if central is not None:
        value["central"] = [central] * 7
    return value


PROVIDER = {
    "provider_version": 1,
    "data_kind": "SYNTHETIC",
    "source": "=SyntheticSource",
    "model_version": "+SyntheticVersion",
    "peril": "@SyntheticPeril",
    "nation": _entry("MODELLED", 0.05, 0.7, 0.4),
    "counties": {
        "Õuna maakond": _entry("MODELLED", 0.1, 0.6, 0.3),
        "Other county": _entry("UNSUPPORTED", 0, 0),
    },
    "municipalities": {
        "Põdra linn": _entry("BOUNDED", 0.2, 0.8, county="Õuna maakond"),
        "Other city": _entry("UNSUPPORTED", 0, 0, county="Other county"),
    },
    "buildings": {
        "81": _entry("MODELLED", 0, 1, 0.1, county="Õuna maakond", municipality="Põdra linn"),
        "Unsupported tag": _entry(
            "UNSUPPORTED", 0, 0, county="Õuna maakond", municipality="Põdra linn"
        ),
        "High tag": _entry("MODELLED", 1, 1, 1, county="Õuna maakond", municipality="Põdra linn"),
    },
}

# Install before the package imports in the installed console process. The audit hook
# records attempted operations even if the application catches the raised exception.
_BOOTSTRAP = """
import atexit
import os
import sys

marker = os.environ["EF028_GUARD_MARKER"]
with open(marker, "w", encoding="ascii") as f:
    f.write("active\\n")


def audit(event, _args):
    if event.startswith("socket.") or event in {
        "subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.startfile"
    }:
        with open(marker, "a", encoding="ascii") as f:
            f.write("blocked " + event + "\\n")
        raise PermissionError("EF-028 offline test guard")


sys.addaudithook(audit)


@atexit.register
def record_peak():
    if sys.platform.startswith("linux"):
        with open("/proc/self/status", encoding="ascii") as status:
            peak = next(int(x.split()[1]) for x in status if x.startswith("VmHWM:")) * 1024
    elif sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD), ("faults", wintypes.DWORD),
                ("peak", ctypes.c_size_t), ("working", ctypes.c_size_t),
                ("peak_paged", ctypes.c_size_t), ("paged", ctypes.c_size_t),
                ("peak_nonpaged", ctypes.c_size_t), ("nonpaged", ctypes.c_size_t),
                ("pagefile", ctypes.c_size_t), ("peak_pagefile", ctypes.c_size_t),
            ]

        kernel = ctypes.WinDLL("kernel32")
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        query = kernel.K32GetProcessMemoryInfo
        query.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        counters = Counters(cb=ctypes.sizeof(Counters))
        if not query(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
            return
        peak = counters.peak
    else:
        return
    with open(marker, "a", encoding="ascii") as f:
        f.write(f"peak {peak}\\n")
"""


def _snapshot(folder):
    result = {}
    for p in folder.rglob("*"):
        data = p.lstat()
        if stat.S_ISLNK(data.st_mode):
            value = ("symlink", os.readlink(p))
        elif stat.S_ISREG(data.st_mode):
            value = ("file", p.read_bytes())
        else:
            value = ("directory",)
        result[p.relative_to(folder)] = value
    return result


@pytest.fixture
def ef028(tmp_path):
    import openpyxl

    path = tmp_path / "work"
    path.mkdir()
    harness = tmp_path / "guard"
    harness.mkdir()
    (harness / "sitecustomize.py").write_text(_BOOTSTRAP, encoding="utf-8")
    marker = harness / "audit.txt"
    source = path / "SyntheticPrivateInput.xlsx"
    map_file = path / "SyntheticPrivateMap.json"
    provider = path / "SyntheticPrivateProvider.json"
    output = path / "enriched.xlsx"
    report = path / "report.xlsx"
    sheet = "SyntheticPrivateSheet"

    def write_json(file, value):
        file.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")

    def book(rows=(), *, features=False, cols=HEADERS):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = sheet
        ws.append(cols)
        for row in rows:
            ws.append(row)
        if features:
            _decorate(wb, ws)
        wb.save(source)
        wb.close()

    def run(*args, fault="", timeout=180, require_portfolio=True):
        marker.unlink(missing_ok=True)
        (harness / "sitecustomize.py").write_text(_BOOTSTRAP + fault, encoding="utf-8")
        env = os.environ.copy()
        env.update(
            PYTHONPATH=str(harness),
            PYTHONDONTWRITEBYTECODE="1",
            PYTHONUTF8="1",
            EF028_GUARD_MARKER=str(marker),
            EF028_TEST_IN=str(source),
            EF028_TEST_OUT=str(output),
            EF028_TEST_REPORT=str(report),
        )
        result = subprocess.run(
            [sys.executable, "-m", "eestifloodrisk", *map(str, args)],
            cwd=path,
            env=env,
            capture_output=True,
            encoding="utf-8",
            timeout=timeout,
            check=False,
        )
        assert marker.is_file(), "Offline test guard did not start"
        audit = marker.read_text(encoding="ascii").splitlines()
        assert audit[0] == "active" and not any(line.startswith("blocked ") for line in audit)
        peak = next((int(line.split()[1]) for line in audit if line.startswith("peak ")), None)
        if require_portfolio and "invalid choice" in result.stderr and "portfolio" in result.stderr:
            pytest.fail("Installed command rejected EF-028 subcommand as missing", pytrace=False)
        return SimpleNamespace(
            returncode=result.returncode,
            stdout=result.stdout,
            stderr=result.stderr,
            peak=peak,
        )

    def args(**overrides):
        values = {
            "input": source,
            "sheet": sheet,
            "map": map_file,
            "provider": provider,
            "out": output,
            "report": report,
        }
        values.update(overrides)
        return (
            "portfolio",
            *(item for key, val in values.items() for item in (f"--{key}", val)),
        )

    def good(*, count=None, warnings=(), **kwargs):
        protected = {file: file.read_bytes() for file in (source, map_file, provider)}
        before = _snapshot(path)
        res = run(*args(), **kwargs)
        assert res.returncode == 0, (res.returncode, res.stderr)
        assert res.stderr == ""
        lines = res.stdout.splitlines()
        assert len(lines) >= 2 and lines[0] == SUCCESS
        assert re.fullmatch(r"Rows with data: [0-9]+", lines[1])
        assert lines[2:] == [f"Warning: {w}" for w in WARNING_TEXTS if f"Warning: {w}" in lines[2:]]
        assert output.is_file() and report.is_file()
        assert all(file.read_bytes() == data for file, data in protected.items())
        assert set(_snapshot(path)) - set(before) == {
            output.relative_to(path),
            report.relative_to(path),
        }
        if count is not None:
            assert lines[1] == f"Rows with data: {count}"
        for index in warnings:
            assert f"Warning: {WARNING_TEXTS[index - 1]}" in lines[2:]
        report_book = openpyxl.load_workbook(report, read_only=True)
        try:
            reported = list(
                report_book["Summary"].iter_rows(min_row=21, max_col=2, values_only=True)
            )
            assert reported == [("Warning", line.removeprefix("Warning: ")) for line in lines[2:]]
        finally:
            report_book.close()
        return res

    def bad(code, *, argv=None, private=(), **kwargs):
        before = _snapshot(path)
        res = run(*(args() if argv is None else argv), **kwargs)
        assert res.returncode == 2, (res.returncode, res.stderr)
        assert res.stdout == ""
        lines = res.stderr.splitlines()
        assert len(lines) == 1
        prefix = f"Cannot give a result. [{code}] "
        assert res.stderr == prefix + ERROR_MESSAGES[code] + "\n"
        assert "Traceback" not in lines[0]
        for secret in (
            str(path),
            source.name,
            map_file.name,
            provider.name,
            sheet,
            *private,
        ):
            assert secret.casefold() not in lines[0].casefold()
        assert _snapshot(path) == before, "Failure changed the working directory"
        return lines[0]

    def product_rows():
        wb = openpyxl.load_workbook(output)
        try:
            ws = wb[sheet]
            first = next(c.column for c in ws[1] if c.value == COLUMNS[0])
            assert tuple(ws.cell(1, first + i).value for i in range(len(COLUMNS))) == COLUMNS
            assert ws.max_column == first + len(COLUMNS) - 1
            return [
                dict(zip(COLUMNS, ws[row][first - 1 :], strict=True))
                for row in range(2, ws.max_row + 1)
            ]
        finally:
            wb.close()

    def rewrite(member, transform, *, extras=(), compress=ZIP_DEFLATED):
        alternate = path / "fixture-build.zip"
        with (
            ZipFile(source) as incoming,
            ZipFile(alternate, "w", compression=compress) as outgoing,
        ):
            assert member is None or member in incoming.namelist()
            for item in incoming.infolist():
                value = incoming.read(item)
                if item.filename == member:
                    value = transform(value)
                if value is not None:
                    outgoing.writestr(item.filename, value)
            for name, value in extras:
                outgoing.writestr(name, value)
        shutil.move(alternate, source)

    write_json(map_file, MAP)
    write_json(provider, PROVIDER)
    book([("SyntheticPrivateID", "Õuna maakond", "Põdra linn", 81, "Äri", 7)])
    return SimpleNamespace(
        path=path,
        source=source,
        map_file=map_file,
        provider_file=provider,
        output=output,
        report=report,
        sheet=sheet,
        book=book,
        mapping=copy.deepcopy(MAP),
        provider=copy.deepcopy(PROVIDER),
        write_json=write_json,
        args=args,
        run=run,
        good=good,
        bad=bad,
        product_rows=product_rows,
        rewrite=rewrite,
        harness=harness,
    )


def _decorate(wb, ws):
    from datetime import date

    from openpyxl.formatting.rule import CellIsRule
    from openpyxl.styles import Font, PatternFill
    from openpyxl.workbook.defined_name import DefinedName
    from openpyxl.worksheet.datavalidation import DataValidation
    from openpyxl.worksheet.formula import ArrayFormula
    from openpyxl.worksheet.hyperlink import Hyperlink
    from openpyxl.worksheet.table import Table

    ws["F2"].font = Font(bold=True, italic=True, color="FF234567")
    ws["F2"].fill = PatternFill("solid", fgColor="FFF1DEBC")
    ws["F2"].number_format = "0.0000"
    ws["G1"] = "Decorative column"
    ws["G2"] = date(2022, 3, 4)
    ws["G3"] = True
    ws["G4"] = "#DIV/0!"
    ws["G5"] = "=SUM(F2:F4)"
    ws["G6"] = ArrayFormula("G6:G7", "=ROW(G6:G7)")
    ws["G7"] = 7
    ws["G8"] = "link"
    ws["G8"].hyperlink = Hyperlink(ref="G8", location="'Other'!A1")
    ws["F10"] = "Merged"
    ws.merge_cells("F10:G10")
    ws.row_dimensions[3].hidden = True
    ws.row_dimensions[4].height = 25
    ws.column_dimensions["G"].hidden = True
    ws.column_dimensions["F"].width = 28
    ws.freeze_panes = "B2"
    ws.auto_filter.ref = "A1:F4"
    ws.auto_filter.add_filter_column(4, ["Äri"])
    ws.add_table(Table(displayName="SyntheticTable", ref="A1:F4"))
    wb.defined_names.add(DefinedName("SyntheticName", attr_text=rf"'{ws.title}'!\$F\$2"))
    valid = DataValidation(type="whole", operator="between", formula1="0", formula2="20")
    valid.add("F2:F4")
    ws.add_data_validation(valid)
    ws.conditional_formatting.add("F2:F4", CellIsRule(operator="greaterThan", formula=["6"]))
    ws.page_setup.orientation = "landscape"
    ws.print_options.horizontalCentered = True
    ws.protection.sheet = True
    wb.security.lockStructure = True
    for name, state in (("Other", "hidden"), ("Third", "veryHidden")):
        other = wb.create_sheet(name)
        other.sheet_state = state
        other["A1"] = "Invented"
