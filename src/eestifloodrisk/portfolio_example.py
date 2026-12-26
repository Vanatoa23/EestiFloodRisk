"""Write an invented portfolio with its column map and provider, to try the portfolio command."""

import json
import os

import openpyxl
from openpyxl.styles import Font

from eestifloodrisk.portfolio import check_path, new_place
from eestifloodrisk.workbook import RefusalError

SHEET = "Portfell"
TITLE = "Leiutatud näidisportfell - invented example, no real property"
HEADERS = ("Tunnus", "Maakond", "Omavalitsus", "Hoone", "Kasutus", "Pindala m2", "Hind m2", "Kokku")
NORTH, SOUTH = "Põhjala näidismaakond", "Lõunaääre näidismaakond"
TOWN, PARISH, ISLAND = "Kõrgemäe näidislinn", "Jõeäärse näidisvald", "Üksiksaare näidisvald"
ROWS = (
    ("N-01", NORTH, TOWN, "HOONE-1", "Eluhoone", 82, 1500),
    ("N-02", NORTH, TOWN, "HOONE-2", "Ärihoone", 640, 1100),
    ("N-03", NORTH, TOWN, "HOONE-3", "Eluhoone", 55, 1720),
    ("N-04", NORTH, PARISH, "HOONE-4", "Eluhoone", 120, 640),
    ("N-05", NORTH, PARISH, None, "Eluhoone", 98, 700),
    ("N-06", NORTH, None, None, "Ärihoone", 1500, 480),
    None,
    ("N-07", SOUTH, ISLAND, "HOONE-5", "Eluhoone", 74, 820),
    ("N-08", SOUTH, ISLAND, "HOONE-9", "Laohoone", 900, 310),
    ("N-09", SOUTH, TOWN, "HOONE-1", "Eluhoone", 82, 1500),
    ("N-10", None, None, None, "Eluhoone", 61, 950),
    ("N-10", "Tundmatu näidismaakond", None, None, None, 45, 900),
)
COLUMN_MAP = {
    "map_version": 1,
    "header_row": 3,
    "row_id": "Tunnus",
    "county": "Maakond",
    "municipality": "Omavalitsus",
    "segment": "Kasutus",
    "building_key": "Hoone",
    "segment_values": {"Eluhoone": "RESIDENTIAL", "Ärihoone": "COMMERCIAL"},
}


def _values(status: str, *lists: list, **places: str) -> dict:
    names = {"MODELLED": ("low", "central", "high"), "BOUNDED": ("low", "high"), "UNSUPPORTED": ()}
    return {"status": status, **places, **dict(zip(names[status], lists, strict=True))}


def _provider() -> dict:
    town = {"county": NORTH, "municipality": TOWN}
    parish = {"county": NORTH, "municipality": PARISH}
    island = {"county": SOUTH, "municipality": ISLAND}
    return {
        "provider_version": 1,
        "data_kind": "SYNTHETIC",
        "source": "Invented example numbers",
        "model_version": "example-1",
        "peril": "Invented flood",
        "nation": _values(
            "MODELLED",
            [0.001, 0.003, 0.005, 0.01, 0.015, 0.02, 0.03],
            [0.004, 0.012, 0.02, 0.039, 0.058, 0.077, 0.113],
            [0.01, 0.03, 0.049, 0.096, 0.14, 0.182, 0.26],
        ),
        "counties": {
            NORTH: _values(
                "MODELLED",
                [0.002, 0.006, 0.01, 0.02, 0.03, 0.04, 0.058],
                [0.006, 0.018, 0.03, 0.058, 0.086, 0.113, 0.165],
                [0.015, 0.044, 0.073, 0.14, 0.203, 0.261, 0.365],
            ),
            SOUTH: _values("UNSUPPORTED"),
        },
        "municipalities": {
            TOWN: _values(
                "MODELLED",
                [0.003, 0.009, 0.015, 0.03, 0.044, 0.058, 0.086],
                [0.01, 0.03, 0.049, 0.096, 0.14, 0.182, 0.26],
                [0.02, 0.059, 0.096, 0.183, 0.261, 0.332, 0.455],
                county=NORTH,
            ),
            PARISH: _values(
                "BOUNDED",
                [0.005, 0.015, 0.025, 0.049, 0.072, 0.095, 0.14],
                [0.04, 0.115, 0.185, 0.335, 0.458, 0.558, 0.706],
                county=NORTH,
            ),
            ISLAND: _values("UNSUPPORTED", county=SOUTH),
        },
        "buildings": {
            "HOONE-1": _values(
                "MODELLED",
                [0.03, 0.087, 0.141, 0.263, 0.367, 0.456, 0.599],
                [0.05, 0.143, 0.226, 0.401, 0.537, 0.642, 0.785],
                [0.08, 0.221, 0.341, 0.566, 0.714, 0.811, 0.918],
                **town,
            ),
            "HOONE-2": _values("MODELLED", [0] * 7, [0] * 7, [0.001] * 7, **town),
            "HOONE-3": _values("UNSUPPORTED", **town),
            "HOONE-4": _values(
                "BOUNDED",
                [0.01, 0.03, 0.049, 0.096, 0.14, 0.182, 0.26],
                [0.1, 0.271, 0.41, 0.651, 0.794, 0.878, 0.958],
                **parish,
            ),
            "HOONE-5": _values("UNSUPPORTED", **island),
        },
    }


def _portfolio() -> openpyxl.Workbook:
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = SHEET
    sheet["A1"] = TITLE
    header = COLUMN_MAP["header_row"]
    for column, text in enumerate(HEADERS, 1):
        sheet.cell(header, column, text).font = Font(bold=True)
        sheet.column_dimensions[sheet.cell(header, column).column_letter].width = 24
    for row, values in enumerate(ROWS, header + 1):
        if values:
            for column, value in enumerate(values, 1):
                sheet.cell(row, column, value)
            sheet.cell(row, len(HEADERS), f"=F{row}*G{row}").number_format = "#,##0"
    sheet.freeze_panes = sheet.cell(header + 1, 2)
    return book


def run(options, write) -> None:
    """The portfolio-example command."""
    folder = check_path(options.out_dir).rstrip(f"{os.sep}{os.altsep or ''}")
    new_place(folder)
    written = [os.path.join(folder, n) for n in ("portfolio.xlsx", "map.json", "provider.json")]
    made = False
    try:
        os.mkdir(folder)
        made = True
        _portfolio().save(written[0])
        for path, value in zip(written[1:], (COLUMN_MAP, _provider()), strict=True):
            with open(path, "x", encoding="utf-8", newline="\n") as file:
                file.write(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
        write(f"Wrote the example files. Synthetic data only.\nSheet name: {SHEET}\n")
    except BaseException as error:
        if made:
            for path in written:
                if os.path.lexists(path):
                    os.unlink(path)
            os.rmdir(folder)
        if isinstance(error, OSError | ValueError | AttributeError):
            raise RefusalError("WRITE") from None
        raise
