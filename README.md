# EestiFloodRisk

An open research project on a narrow question: **at a given place in Estonia, what
evidence of surface water did satellites record on a date, how does it differ from a
reference date, and how far can that evidence be trusted?**

**Status: synthetic demonstration, and one command for historical water.** The method for
comparing two dates runs end to end on invented numbers. No satellite image has been opened,
and official data has so far only been downloaded for private checks. The `water-history`
command describes an actual place: what a published dataset recorded there in the past, if you
have its file. It says nothing about flood risk. No accuracy has been measured. Do not use this
repository for safety, insurance or property decisions.

## Try it

Python 3.12 or 3.13 is required. From a copy of this repository:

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

A third command reports how often satellites recorded water in the cells around a place, from
March 1984 to December 2024:

```text
eestifloodrisk water-history --lon LONGITUDE --lat LATITUDE --manifest FILE
```

It reads one tile of the JRC Global Surface Water dataset, which is not in this repository, and
a small JSON file that describes your copy of it. See
[data sources](docs/data-sources.md#historical-water-tile) for both. The command downloads and
sends nothing. This is **historical observed water, not flood risk**: it does not separate floods
from permanent or seasonal water, and a percentage is neither a share of years nor a chance of
flooding. Read the [limitations](docs/limitations.md#of-the-historical-water-command) first.

## What it will and will not say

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

The tests need no network. They show that the code follows the method, not that the method
maps floods correctly.

## Licence

No licence has been chosen for this repository yet. External datasets keep their own
terms, listed in [data sources](docs/data-sources.md).
