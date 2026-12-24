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
| NUM-13 | Green 0.02, NIR −0.01 | Unknown, although the formula gives 3 |

## Spatial cases

| Case | Milestone |
|---|---|
| Cell edges, half-cell offsets and grid corners | EF-010 |
| Polygon overlap against hand-computed areas; invalid polygons rejected | EF-010 |
| Overlap areas in JSON within 10⁻⁹ m² of exact areas; a tiny part next to a large one stays visible in JSON and text | EF-010 |
| Exact boundary areas (0.1, 0.15, 0.25 m² and one step either side) follow the frozen text rule | EF-010 |
| CRS mismatch and unknown vertical reference rejected | EF-010 |
| WGS 84 to EPSG:3301 against independent control points; round trip under 0.10 m | EF-020 |
| Swapped easting/northing and longitude/latitude rejected | EF-020 |
| Coverage exactly at, just below and just above 80 %, 70 % and 99 % | EF-010 |
| Quality mask takes precedence over a valid index | EF-010 |
| Saturated band with an otherwise usable quality class is unknown | EF-010 |
| Nodata preserved through resampling | EF-030 |
| Pair selection on invented catalogues: ties, missing ice evidence, conflicting ice sources, duplicate editions | EF-030 |
| No qualifying pair, tested separately for no eligible acquisition and for an event without a reference | EF-030 |
| Index exactly on −0.10, 0 and +0.10, and one count to either side | EF-010 |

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

- The daily mean water level (cm above the station zero) in the Environment Agency's
  [historical level and flow data](https://keskkonnaportaal.ee/et/avaandmed/hudroloogilise-seire-andmestik).
  Hourly, minimum, maximum and overpass-time values are not mixed in. EF-020 must confirm
  the field and its definition in the downloaded file. Until then no pair may be selected.
- An acquisition belongs to the calendar day of its sensing start in Estonian local time
  (Europe/Tallinn), unless EF-020 finds that the series uses another documented day
  boundary. In that case that boundary is used for every date.
- Days flagged by the source as missing, estimated or doubtful are excluded.
- Stages stay relative to the station zero. They are ranked and compared only if the
  source confirms that the zero did not change across the search window. If it did change
  and the source gives the size of the change, stages are first brought to one zero. If
  neither is confirmed, no pair can be selected. The absolute height of the zero is not
  needed, so the open 1 cm issue in the [scientific method](scientific-method.md) does not
  block selection.

### Search windows

The rule below takes a place and a window. The windows are 1 March to 30 June of the
stated years.

| Purpose | Place | Years | Treatment |
|---|---|---|---|
| Development | Pilot square | 2023 and 2024 | Pooled: one pair from both years |
| Time holdout | Pilot square | 2025 | One pair |
| Place holdout | Rannu-Jõesuu square | 2023, 2024, 2025 | Separate: at most one pair per year |

### Eligibility

An acquisition in the window is eligible if all of these hold:

1. At least 80 % of the analysis cells are classified.
2. Snow and ice (SCL class 11) cover at most 1 % of the square and none of the river.
   This is counted on the native 20 m SCL pixels whose centres lie in the square. A pixel
   belongs to the river if its centre lies inside a flowing-water area of the topographic
   database that belongs to the Emajõgi. The extract is taken once, in EF-020, before any
   image is opened, and is used for every acquisition.
3. A stage as defined above exists for its day.
4. An official observation or report for that calendar day, at the station or naming the
   reach, states that the river was free of ice. If there is none, or if any official
   source reports ice there that day, the acquisition is excluded. Water temperature does
   not count: the agency's sensors sit near the river bed and cannot show surface ice.
   "Official source" means a source on the frozen ice-source list described below, and
   nothing else.

### Ice-source list

EF-020 must fix this list and publish it before any image is opened. Until it is
published, no acquisition is eligible and the result is "no qualifying pair". The list
names:

- each official dataset, bulletin or news archive, with provider and address, and the
  station or reach it covers
- the exact query or search words used in each, in Estonian and English
- one retrieval cutoff date. Records published later are not used
- how each source writes "ice" and "no ice". Silence is never read as "no ice"

The same list and cutoff apply to every acquisition and every holdout. The selection record
quotes the entry found, or states that none was found, for each acquisition and source.
Changing the list needs a new version of this contract and a full repeat of the selection.

### Selection

If no acquisition is eligible, the result is "no qualifying pair" and the steps below are
not run.

1. The **event** is the eligible acquisition with the highest stage. Ties go to the
   earliest sensing start.
2. The **reference** is an eligible acquisition whose day is at most 45 calendar days
   before or after the event day and inside the same window, with a stage at least 30 cm
   lower and at least 70 % of cells classified on both dates. The smallest difference in
   days wins. Ties go to the earlier sensing start.
3. If that event has no reference, the result is "no qualifying pair". A lower event is
   not substituted and the rule is not relaxed.

Every completed search is published, including one that ends in "no qualifying pair". The
[selection record](data-sources.md) lists every acquisition considered with its stage, ice
evidence, coverage values, the outcome of each condition and the reason for exclusion. No
pair is known to qualify yet.

## Proposed amendment: contract version 2.0 (not in use)

### Status

This amendment is proposed and not in use. No catalogue has been queried under it and no
image has been opened under it. Version 1.0 applies until this section records an adoption
date. Changing a rule later needs a new version and a full repeat of the selection.

### What is unchanged

Rule B0 and its threshold are unchanged. The sensitivity thresholds -0.10, 0 and +0.10, the
80 % and 70 % coverage limits, the snow and ice limits, the places, windows and holdouts,
the stage definition, the ranking, the ties, the 45 days and the 30 cm are all unchanged.

### Before a search can run

All of the following must be true before a search can run:

- The daily stage series has been accepted for use in this project.
- Its day boundary is recorded.
- The source confirms that the station zero did not change across the search window,
  or gives the size of the change.
- The ice-source list is published.
- The river outline from the topographic database, needed by condition 2 of "Eligibility"
  in version 1.0, has been extracted.
- A seasonal date (see below) is recorded for at least one of the years searched.

Without any date the seasonal screen is unknown for every acquisition, so the search could
not find a pair. If any is missing, the result is "not run" and the missing items are named.
"Not run" is not "no qualifying pair": a search that never ran says nothing about whether a
pair exists. Today the answer is "not run": the selection depends on the gauge stage, that
work is paused and its series has not been accepted, the ice-source list is not published,
and the river outline has not been extracted. Version 1.0 says "no qualifying pair" while
the list is unpublished; this version says "not run" instead, because an unrun search
cannot support the claim that no pair exists.

### Ice rule in two steps

The two steps together replace condition 4 of "Eligibility" in version 1.0.

#### Step 1: seasonal screen

Each year has at most one recorded seasonal date: the day on which the named official source
says Lake Võrtsjärv, from which the Emajõgi flows, became completely free of ice, or, if the
source says it only for its observation point on the lake, the day for that point. Before
that date: fail. On or after it: pass. No recorded date for that year: unknown. This step
can only exclude. A pass does not show that the river was free of ice.

#### Step 2: local evidence for the acquisition's own calendar day

The evidence must come from the ice-source list and must name the gauge station of the place
being searched or the reach. Any report of ice: fail, even if another report says free of
ice. Otherwise a report that says the river was free of ice: pass. Otherwise unknown. No
report, an unclear report, an unexplained code or number, and a statement for the whole
country or for the lake are all unknown.

#### Combining the two steps

The two steps are judged separately and both results are logged. An acquisition needs
a pass in both. Unknown is excluded like a fail, but it is logged as unknown.

### Results per condition

All five conditions are judged and logged for every acquisition, even after one has failed.

| Condition | Pass | Fail | Unknown |
|---|---|---|---|
| Coverage | at least 80 % of cells classified | below 80 % | cannot be computed |
| Snow and ice in the image | unchanged from version 1.0 | unchanged | cannot be computed |
| Stage | value exists and is not flagged as missing, estimated or doubtful | never | no value, or flagged as missing, estimated or doubtful |
| Seasonal screen | on or after the seasonal date | before the seasonal date | no recorded date |
| Local ice evidence | a report says the river was free of ice, and no report of ice | any report of ice | none, unclear or not local |

Eligible means five passes.

### Results of the search

Exactly three results are possible: "not run", "no qualifying pair", "pair". If the event
has no reference, the result is "no qualifying pair" and the record still names that event.
No rule is relaxed after results are seen. The record also lists every excluded acquisition
whose stage is higher than that of the event, or every excluded one with a stage if there
is no event, with the reasons, because a higher water level may have been missed.

### Seasonal dates

| Year | Date | Source | Where it applies | What the source says (translated) |
|---|---|---|---|---|
| 2023 | 12 April 2023 | [yearbook 2023](https://storymaps.arcgis.com/stories/63c97f5c82eb4f13b301dd8900a9f465) | Lake Võrtsjärv | Võrtsjärv was completely free of ice on 12 April |
| 2024 | 3 April 2024 | [yearbook 2024](https://storymaps.arcgis.com/stories/cf7d9fb02ec64644a27ceffc310118ce) | observation point at Rannu-Jõesuu, Lake Võrtsjärv | At the observation point the lake was finally free of ice phenomena on 3 April |
| 2025 | not recorded | none | not applicable | not read |

For 2023, the same yearbook also says that the lasting ice cover broke up at the
Rannu-Jõesuu station in early April; the later statement, that the lake was completely
free of ice, is used. For 2025, the step is unknown until someone who does not tune the
method records the date from the ice section of that yearbook alone; the time holdout
cannot be searched until that date is recorded. Both yearbooks are from the Estonian
Environment Agency. They also say that rivers were free of ice by mid-March, in 2023 a few
days later in eastern Estonia. That is not used as local evidence, because it names neither
the day nor the reach.

### Known bias

The project had already read when the high water came before the seasonal dates were proposed:
the largest flood-season flow at Tartu in 2023 was on 2 April, and the 2024 peaks came around
5 and 29 March. The seasonal screen excludes all of them. The rule therefore makes a
high-water pair less likely, and 2023 and 2024 can only be development data, never blind
evidence.

### Still open

No source on record gives daily local ice evidence for the reach, so step 2 is expected to be
unknown on almost every day and "no qualifying pair" is the likely result even when a search
can run. That would be a correct result. The question closes only if the Environment Agency's
own ice notes for the reach become available, or if a local ice-screening method, independent
of rule B0, is written down in advance with its limits. This version contains no such method.

### Difference from version 1.0

| Rule | Version 1.0 | Version 2.0 | Reason |
|---|---|---|---|
| Ice rule | one condition on the day | two steps, both must pass | separates screen from local |
| Precondition missing | "no qualifying pair" | "not run", items named | unrun search says nothing |
| Unknown and fail | not separated | unknown logged apart from fail | missing stays visible |

## Holdouts (frozen)

| Holdout | Place | Acquisitions | Use |
|---|---|---|---|
| Time | Pilot square | 1 March to 30 June 2025 | Scored |
| Place | Easting 623800 to 625800, northing 6472650 to 6474650 (EPSG:3301), around the Rannu-Jõesuu station at 58°23′07.661″ N, 26°08′02.517″ E | 1 March to 30 June in 2023, 2024 and 2025 | Scored |
| Stress case | Pilot square | February 2025 | Described, never scored |

The place holdout is on another reach of the Emajõgi, over 30 km from the pilot, and
shares no cells with it. Each scored holdout uses the eligibility and selection rules above
with its own window and the stage of its own station.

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
guarantee statistical adequacy. Neighbouring pixels are not independent samples. Block
size, block origin and the allocation of samples to blocks and classes are fixed and
published together with the labelling rule, before any prediction is seen.

Two results are scored separately and never pooled. The primary one is the water class on
the event date, scored against labels for that date. The secondary one is "newly detected
water candidate". It needs independent labels for **both** dates at the same place, and is
withheld without them, because event-date labels cannot tell new water from permanent
water.

A label counts for a date only if it was observed within 3 hours of the satellite
overpass. Any other label is treated as unknown truth. The limit is an engineering choice
fixed in advance. Places whose true state is unknown on a needed date are left out and
counted. Unknown predictions are left out of the confusion
matrix and counted in the abstention rate.

Reported together for each: confusion matrix, precision, recall, F1, intersection over union,
class balance, coverage, abstention rate, and uncertainty by spatial block or event.
The comparison baselines are rule B0 and "mapped water stays water".

If this evidence cannot be obtained, coverage and limitations are published without an
accuracy claim.

## Reproducibility

- Same inputs and locked environment give identical classes, masks and report text.
- Mandatory tests need no network and no credentials.
- CI tests the exact commit under review, and separately its merge with the main branch.
- A passing CI run shows only that the checks it lists have passed. From
  EF-010 those are the cases above marked EF-010 and the numerical cases, on invented data. No
  CI result shows that the method maps floods correctly.
