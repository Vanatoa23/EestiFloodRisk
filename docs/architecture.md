# Architecture and milestones

Contract version 1.0. A later change needs a new version, a reason and a date, and
applies only to results produced after it.

## Product question

> At this location, what evidence of surface water exists for the selected date, how
> does it compare with a reference date, what gauge and terrain context is available,
> and how trustworthy is that evidence?

The product does **not** estimate flood probability, water depth, damage or loss. The
[portfolio workbook](#portfolio-workbook-synthetic) carries invented probabilities only.

## Pilot region (frozen)

| Property | Value |
|---|---|
| River and place | Emajõgi, Tartu |
| Anchor | Official Tartu hydrometric station, 58°22′48.079″ N, 26°43′34.251″ E |
| Anchor in EPSG:3301 | easting 659442.75 m, northing 6474301.30 m |
| Anchor snapped to the 10 m grid | easting 659440, northing 6474300 |
| Pilot square | easting 658440 to 660440, northing 6473300 to 6475300 |
| Analysis grid | 200 × 200 cells of 10 m, edges on multiples of 10 m |

The station page does not name the datum of its coordinates. They are treated as
WGS 84. The published EST97 to WGS 84 transformation is a null transformation, so an
error of up to about a metre is possible; it cannot move the anchor by a grid cell in a
way that matters, because the square above is now fixed by its own coordinates.

The geographic holdout is a second square of the same size, defined by the same rule
around the official Rannu-Jõesuu station. See [validation.md](validation.md).

## Data flow

```text
official source or synthetic fixture
  -> manifest check (provenance, licence, CRS, units)      reject if incomplete
  -> bounded input arrays                                  reject if inconsistent
  -> per-date water classification on the native grid      water / non-water / unknown
  -> comparison of event and reference date                unknown if either is unknown
  -> gauge and terrain context, shown beside the evidence  never combined into a depth
  -> optional building footprint overlap                   geometry only
  -> location result with evidence category and provenance
```

A step that cannot produce a valid value returns "unknown" with a reason or stops with
an error. No step substitutes, interpolates or defaults to "dry". A failed real-data
request never falls back to synthetic data.

## Portfolio workbook (synthetic)

EF-028 proves a workbook flow, not a flood estimate. It is separate from the satellite
evidence above and shares no data with it.

```text
.xlsx, column map, invented provider file
  -> size, ZIP and XML checks                              reject before the workbook is opened
  -> allowlist of parts, elements and attributes           reject what could not be kept
  -> column map, provider file, sheet, row and cell limits reject if incomplete or too large
  -> basis per row: building, municipality, county, nation national average if contradictory
  -> 30 added columns, saved under a temporary name
  -> comparison of every cell and setting with the input   no output if anything differs
  -> report, calculated from the saved output
  -> both files get their final names                      both or neither
```

| Module | Task |
|---|---|
| `workbook.py` | Read and check the package, put back what openpyxl changes, compare |
| `portfolio.py` | Paths, column map, provider file, row rules, added columns, output files |
| `portfolio_report.py` | The report workbook |
| `portfolio_example.py` | The invented example |

The provider file must declare its data as `SYNTHETIC`, and every row and report sheet carries
the label `SYNTHETIC - NOT A REAL ESTIMATE`. Probabilities are copied, never calculated,
clipped or repaired. A range without a central value stays without one.

## Technology

- Python 3.12, with dependencies locked by hash.
- NumPy for arrays. Raster, projection and geometry libraries (Rasterio, PyProj,
  Shapely) are added only in the milestone that first needs them.
- openpyxl for `.xlsx` files. It drops what it does not know, so the package reads the XML
  itself before and after.
- No database, server, paid service, paid basemap or trained model.
- Mandatory tests run offline on synthetic data.

## Milestones

| ID | Deliverable | Exit gate |
|---|---|---|
| EF-000 | This contract, source inventory and evaluation protocol | Independent review |
| EF-010 | Synthetic end-to-end pipeline | Analytical, provenance and rejection tests |
| EF-020 | Official Tartu gauge, terrain and land-cover extracts | CRS, semantics, licence and lineage verified |
| EF-030 | Real Sentinel-2 observation pair | Reproducible classification and quality masks |
| EF-040 | Integrated location result on real data | Coherent evidence, context and limits |
| EF-050 | Building overlap | Permitted footprints, verified geometry |
| EF-060 | Accessible interactive viewer | Complete journey on desktop and mobile |
| EF-070 | Scientific validation report | Holdout evaluation or documented insufficiency |
| EF-080 | Public research preview | All gates above |

EF-028 adds the synthetic portfolio workbook beside this sequence. Its gate is that the
original content is kept and that no invented number can pass for an estimate.

EF-010 is a demonstration on invented numbers. The first result about a real place is
EF-040.

## Expansion beyond Tartu

Other regions reuse the same grid rule, manifests and gates. Expansion requires
repeatable official data access, verified transformations, results from differing
hydrological conditions, geographic holdout evidence and tile-bounded processing.
Coastal, riverine and rainfall flooding are different mechanisms and need separate
treatment. Annual exceedance probability needs its own hydrological research programme.

## Change control

Each change is developed on a branch, reviewed independently of its author at an exact
commit, and tested by hosted CI on that same commit before merging. A new commit
invalidates earlier approvals.
