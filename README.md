# EestiFloodRisk

An open research project on a narrow question: **at a given place in Estonia, what
evidence of surface water did satellites record on a date, how does it differ from a
reference date, and how far can that evidence be trusted?**

**Status: synthetic demonstration.** The method runs end to end on invented numbers. No
satellite image has been opened, official data has so far only been downloaded for
private checks, and nothing here says whether there was water at an actual place. No
accuracy has been measured. Do not use this repository for safety, insurance or property
decisions.

## Try it

Python 3.12 is required. From a copy of this repository:

```text
python -m venv .venv
.venv\Scripts\activate            (Windows)
source .venv/bin/activate         (Linux, macOS)
python -m pip install --require-hashes -r requirements.lock
python -m pip install --no-deps --no-build-isolation .
eestifloodrisk demo
```

The answer describes one point in an invented 40 m × 40 m area: what each date shows, how
the dates compare, how far to trust it, and where the numbers come from. Other points show
other outcomes:

| Command | Outcome |
|---|---|
| `eestifloodrisk demo --x 15 --y 25` | Newly detected water candidate, usable |
| `eestifloodrisk demo --x 25 --y 15` | Newly detected water candidate, limited evidence |
| `eestifloodrisk demo --x 5 --y 25` | Water on both dates |
| `eestifloodrisk demo --x 15 --y 35` | Insufficient evidence, with the reason |
| `eestifloodrisk demo --x 100 --y 5` | Outside the covered area, no result |

Add `--format json` for the full record, including the source details of every dataset.

A second command converts one actual place to Estonian national coordinates (EPSG:3301). It
says nothing about water there:

```text
eestifloodrisk locate --lon 26.7261808 --lat 58.3800219
```

### Portfolio workbook (synthetic only)

Two more commands show how an Excel list of properties could be processed. **Every
probability comes from an invented file, so the result says nothing about real buildings.**

```text
eestifloodrisk portfolio-example --out-dir example
eestifloodrisk portfolio --input example/portfolio.xlsx --sheet Portfell --map example/map.json --provider example/provider.json --out example/result.xlsx --report example/report.xlsx
```

The first command writes an invented portfolio, a column map and a provider file. The second
writes two new files and changes none:

- `result.xlsx`: the same workbook with 30 added columns. For each row they give the invented
  low, central and high probability for 1, 3, 5, 10, 15, 20 and 30 years, and say whether the
  values are for the building or an average of its municipality, county or the whole country.
- `report.xlsx`: counts, averages and a distribution over the rows.

Before anything is written under its final name, the new workbook is compared with the original.
A workbook with a feature that could not be kept, such as a chart, a comment or a macro, is
refused. Everything runs on your own computer; nothing is sent or logged. See the
[limits](docs/limitations.md#of-the-portfolio-workbook).

## What it will and will not say

This table is about the satellite evidence. The probabilities in the portfolio workbook are
invented.

| It will say | It will not say |
|---|---|
| Water was, or was not, detected here on this date | How likely a flood is here |
| This is a newly detected water candidate | How deep the water was |
| The evidence is usable, limited or insufficient, and why | That a building was flooded or damaged |

If the evidence is missing, the answer is "unknown", never "dry".

## Documents

- [Architecture and milestones](docs/architecture.md)
- [Scientific method](docs/scientific-method.md)
- [Data sources and permissions](docs/data-sources.md)
- [Validation protocol](docs/validation.md)
- [Limitations](docs/limitations.md)

The first pilot is a 2 km × 2 km square on the Emajõgi in Tartu.

## Tests

```text
python -m pytest -q
python -m ruff check .
python -m ruff format --check .
python tools/check_repo.py
```

The tests need no network. In hosted CI they run under `tools/offline_guard.py`, which stops
and records any attempt to use it. The largest workbooks are tested only if the environment
variables `EF028_RUN_A1` and `EF028_RUN_LARGE` are `1`. The tests show that the code follows the method, not that the method
maps floods correctly.

## Licence

No licence has been chosen for this repository yet. External datasets keep their own
terms, listed in [data sources](docs/data-sources.md).
