# Validation protocol

Contract version 1.0, frozen before any classification of real imagery. **No accuracy
has been measured. No performance figure is claimed anywhere in this repository.**

## Numerical cases

Expected values are worked out by hand, separately from the production code. NDWI
tolerance is 1e-6 absolute; classes and masks must match exactly.

| ID | Input | Expected |
|---|---|---|
| NUM-01 | Green 0.30, NIR 0.10 | NDWI 0.50, water |
| NUM-02 | Green 0.10, NIR 0.30 | NDWI −0.50, non-water |
| NUM-03 | Equal positive reflectances | NDWI 0, non-water |
| NUM-04 | Both bands zero | Unknown, no division error |
| NUM-05 | Missing or non-finite band | Unknown |
| NUM-06 | Positive index under a cloud mask | Unknown |
| NUM-07 | Synthetic zero 29.77 m, stage 243 cm | 32.20 m |
| NUM-08 | Station zero not verified for the date | Conversion refused |
| NUM-09 | Four 10 m × 10 m candidate cells | 400 m² |
| NUM-10 | Water on both dates | Not a new candidate |
| NUM-11 | Reference missing | Comparison unknown |
| NUM-12 | Building only touches a candidate cell edge | Zero overlap |

## Spatial cases

| Case | Milestone |
|---|---|
| Cell edges, half-cell offsets and grid corners | EF-010 |
| Polygon overlap against hand-computed areas; invalid polygons rejected | EF-010 |
| CRS mismatch and unknown vertical reference rejected | EF-010 |
| WGS 84 to EPSG:3301 against independent control points; round trip under 0.10 m | EF-020 |
| Swapped easting/northing and longitude/latitude rejected | EF-020 |
| Coverage exactly at, just below and just above 80 %, 70 % and 99 % | EF-010 |
| Quality mask takes precedence over a valid index | EF-010 |
| Nodata preserved through resampling | EF-030 |
| Pair selection on invented catalogues: ties, missing ice evidence, duplicate editions, no qualifying pair | EF-030 |

A round trip alone does not prove that the right CRS or axis order was used.

## Choosing the real observation pair (frozen)

### What counts as one acquisition

- Sentinel-2 L2A products only, from the one MGRS tile that contains the whole square. If
  several tiles do, the first tile name in alphabetical order is used for every date.
  Tiles are never mosaicked. If no tile contains the square, this contract needs a new
  version.
- One acquisition is one satellite overpass, identified by its sensing start time. Two
  satellites on the same day are two acquisitions.
- If a product exists in several editions, the highest processing baseline is used, then
  the latest generation time, then the last product name in alphabetical order.
- The catalogue query and its full response are saved before any image is opened.

### What counts as the stage

- The daily-step water level published in the Environment Agency's historical series for
  the station. The same published statistic is used for every date; hourly and
  overpass-time values are not mixed in. EF-020 must confirm from the source what the
  statistic is (for example a daily mean). Until then no pair may be selected.
- An acquisition belongs to the calendar day of its sensing start in Estonian local time
  (Europe/Tallinn), unless EF-020 finds that the series uses another documented day
  boundary. In that case that boundary is used for every date.
- Days flagged by the source as missing, estimated or doubtful are excluded.
- Two dates are compared only if the source confirms the same station zero for both.

### Eligibility

An acquisition from 1 March to 30 June in 2023 or 2024 is eligible if all of these hold:

1. At least 80 % of the analysis cells are classified.
2. At most 1 % of the analysis cells are SCL class 11 (snow or ice), counted over all
   cells, and none of them lies in the mapped river.
3. A stage as defined above exists for its day.
4. There is **positive evidence of no ice** on the reach: either the station's ice
   observation for that day states no ice, or, if the station publishes no ice
   observation for that day, its daily water temperature is at least 4 °C on that day and
   each of the seven days before. If neither is available, the acquisition is excluded.

### Selection

1. The **event** is the eligible acquisition with the highest stage. Ties go to the
   earliest sensing start.
2. The **reference** is an eligible acquisition whose day is at most 45 calendar days
   before or after the event day, with a stage at least 30 cm lower and at least 70 % of
   cells classified on both dates. The smallest difference in days wins. Ties go to the
   earlier sensing start.
3. If an event has no reference, it is logged and the next-highest stage is tried.
4. If no pair qualifies, that is the result. The rule is not relaxed.

Every acquisition considered and every exclusion is recorded with its reason. No pair is
known to qualify yet.

## Holdouts (frozen)

| Holdout | Place | Acquisitions | Use |
|---|---|---|---|
| Time | Pilot square | 1 March to 30 June 2025 | Scored |
| Place | Easting 623800 to 625800, northing 6472650 to 6474650 (EPSG:3301), around the Rannu-Jõesuu station at 58°23′07.661″ N, 26°08′02.517″ E | 1 March to 30 June in 2023, 2024 and 2025 | Scored |
| Stress case | Pilot square | February 2025 | Described, never scored |

The place holdout is on another reach of the Emajõgi, over 30 km from the pilot, and
shares no cells with it. Each scored holdout uses the selection rule above unchanged,
separately for each year, with the stage of its own station.

In the stress case ice or cloud may make the imagery unusable. "Unusable" is then the
correct answer.

**Independent events.** Two event dates less than 30 days apart belong to the same flood
event, whichever station they come from. A holdout date in the same flood event as the
development pair does not count as an independent event.

No 2025 acquisition and no acquisition of the place holdout is inspected for tuning. Once
a holdout has influenced a decision, it stops being a holdout.

## Evidence needed for an accuracy statement

A gauge reading is not pixel-level truth, and a modelled hazard map does not show what
one event actually covered. Independent labels are needed, with observation time,
resolution and confidence recorded, and with the labelling rule fixed before predictions
are seen.

Minimum for a first quantitative statement: two independent holdout events, 20 spatial
blocks and 100 independently labelled samples per class. These are minimums and do not
guarantee statistical adequacy. Neighbouring pixels are not independent samples.

Two results are scored separately and never pooled. The primary one is the water class on
the event date. The secondary one is "newly detected water candidate". Unknown cells are
left out of the confusion matrix and counted in the abstention rate.

Reported together for each: confusion matrix, precision, recall, F1, intersection over union,
class balance, coverage, abstention rate, and uncertainty by spatial block or event.
The comparison baselines are rule B0 and "mapped water stays water".

If this evidence cannot be obtained, coverage and limitations are published without an
accuracy claim.

## Reproducibility

- Same inputs and locked environment give identical classes, masks and report text.
- Mandatory tests need no network and no credentials.
- CI tests the exact commit under review, and separately its merge with the main branch.
- A passing CI run shows only that the checks it lists have passed. At this stage those
  are file hygiene checks. Later milestones add the numerical and spatial cases above. No
  CI result shows that the method maps floods correctly.
