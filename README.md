# EestiFloodRisk

An open research project on a narrow question: **at a given place in Estonia, what
evidence of surface water did satellites record on a date, how does it differ from a
reference date, and how far can that evidence be trusted?**

**Status: early research.** The water method runs end to end on invented numbers only. A
separate command reads official water levels from one river gauge in Tartu. No satellite
image has been processed and no accuracy has been measured. Do not use this repository for
safety, insurance or property decisions.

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

### Official water levels for Tartu

```text
mkdir data
eestifloodrisk stage fetch daily --first 2024-03-01 --last 2024-06-30 --save data/daily.json
eestifloodrisk stage show data/daily.json
```

`fetch` needs the internet. It asks the Estonian Environment Agency's public service for the
levels, checks them and saves the unchanged answer in one file. `show` works offline and
reports how many readings are present, missing or withheld, the lowest and highest level,
and the source. Use `hourly` in place of `daily` for hourly means, and `--format json` for
every reading.

Levels are centimetres above the station's own zero, not above sea level. Only 2023 and 2024
can be read: later years are kept unseen for testing.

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
