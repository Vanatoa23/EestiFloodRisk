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
| Nodata preserved through resampling and mosaicking | EF-030 |

A round trip alone does not prove that the right CRS or axis order was used.

## Choosing the real observation pair (frozen)

Search Sentinel-2 L2A acquisitions covering the pilot square from 1 March to 30 June in
2023 and 2024.

1. An acquisition is **eligible** if at least 80 % of the pilot square is classified, at
   most 1 % of it is SCL class 11 (snow or ice), a station stage exists for the same
   calendar day in Estonian local time, and the station record notes no ice that day. If
   ice remarks are unavailable, that is recorded and the SCL condition alone applies.
2. The **event** is the eligible acquisition with the highest stage. Ties go to the
   earliest acquisition.
3. The **reference** is the eligible acquisition closest in time to the event, within 45
   days before or after, with a stage at least 30 cm lower and at least 70 % of the
   square classified on both dates. Ties go to the earlier acquisition.
4. If an event has no reference, it is logged and the next-highest stage is tried.
5. If no pair qualifies, that is the result. The rule is not relaxed.

Every acquisition considered and every exclusion is recorded. No pair is known to
qualify yet.

## Holdouts (frozen)

- **Time:** no 2025 observation is used for development. The February 2025 high water is
  a stress case. Ice or cloud may make it unusable, and "unusable" is then the correct
  answer.
- **Place:** easting 623800 to 625800, northing 6472650 to 6474650 (EPSG:3301), around
  the official Rannu-Jõesuu station at 58°23′07.661″ N, 26°08′02.517″ E. It is on
  another reach of the Emajõgi, over 30 km from the pilot, and shares no cells with it.

Neither is inspected for tuning. Once a holdout has influenced a decision, it stops
being a holdout.

## Evidence needed for an accuracy statement

A gauge reading is not pixel-level truth, and a modelled hazard map does not show what
one event actually covered. Independent labels are needed, with observation time,
resolution and confidence recorded, and with the labelling rule fixed before predictions
are seen.

Minimum for a first quantitative statement: two independent holdout events, 20 spatial
blocks and 100 independently labelled samples per class. These are minimums and do not
guarantee statistical adequacy. Neighbouring pixels are not independent samples.

Reported together: confusion matrix, precision, recall, F1, intersection over union,
class balance, coverage, abstention rate, and uncertainty by spatial block or event.
The comparison baselines are rule B0 and "mapped water stays water".

If this evidence cannot be obtained, coverage and limitations are published without an
accuracy claim.

## Reproducibility

- Same inputs and locked environment give identical classes, masks and report text.
- Mandatory tests need no network and no credentials.
- CI tests the exact commit under review, and separately its merge with the main branch.
- A passing CI run shows that the code follows this contract. It does not show that the
  method maps floods correctly.
