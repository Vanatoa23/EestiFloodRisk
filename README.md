# EestiFloodRisk

An open research project on a narrow question: **at a given place in Estonia, what
evidence of surface water did satellites record on a date, how does it differ from a
reference date, and how far can that evidence be trusted?**

**Status: synthetic demonstration.** The method runs end to end on invented numbers. One
separate command can read one official map extract kept on the user's own computer. No
satellite image has been opened, no other official data is read by this program, and
nothing here says whether there was water at an actual place. No accuracy has been
measured. Do not use this repository for safety, insurance or property decisions.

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

A third command tells how far a place in the Tartu pilot square is from the mapped outline
of the Emajõgi. It needs a local map extract that is not supplied here, and a
[manifest](docs/data-sources.md#manifest-of-the-river-outline) that describes it. The answer
is a distance on a map. It says nothing about water or flooding:

```text
eestifloodrisk river --lon 26.7261808 --lat 58.3800219 --manifest FILE
```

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
