# Scientific method

Contract version 1.0. The key words are deliberate: "water" below means "classified as
water by this rule", not "confirmed water".

## Coordinates, heights and time

| Quantity | Convention |
|---|---|
| Geographic input | WGS 84, always longitude then latitude, decimal degrees |
| Projected coordinates | EPSG:3301, easting then northing, metres |
| Terrain height | EH2000, metres, only when the source states it |
| Gauge stage | Centimetres above that station's own zero |
| Time | ISO 8601 with an explicit offset; the source's own time zone is retained |
| Grid | 10 m cells, row 0 is the northernmost row |

A cell owns its west and north edges. A point on the east or south outer edge of the
grid is outside it.

For Estonia, valid eastings and northings do not overlap, nor do valid longitudes and
latitudes, so swapped coordinates are detected by range checks and rejected.

The synthetic fixture uses its own engineering coordinate system, `LOCAL-SYNTHETIC`, so
its output cannot be placed on a map of Estonia by mistake.

## Reflectance

Sentinel-2 L2A digital numbers become surface reflectance with values read from the
product's own metadata:

```text
reflectance = (DN + offset of that band) / quantification
```

| Processing baseline | Offset |
|---|---|
| 04.00 or later | Read from the product separately for each band (typically −1000). Missing: rejected |
| Before 04.00 | 0. The offset field did not exist then |
| Not stated | Rejected |

The quantification value must be present, finite and positive, otherwise the product is
rejected. Before conversion, a cell becomes unknown if either band

- holds a special value declared in the product metadata (nodata, usually 0, or saturated,
  usually 65535), or
- is flagged by that band's own quality mask in the product (saturated, defective, no data
  or lost data).

A product without the declared special values or without the band quality masks is
rejected. These checks come before, and in addition to, the coarser quality classes
below.

Negative reflectance is a legitimate product value over very dark surfaces, but it can
push the index outside −1 to 1. Rule B0 is therefore defined only for non-negative
reflectance, and a negative value gives unknown (case NUM-13). This is a deliberate part
of the rule, and its cost is that some dark water will be lost. Reflectance above 1 is physically
possible and is kept.

## Water rule B0

```text
NDWI = (green - NIR) / (green + NIR)      green = B03, NIR = B08, both 10 m
water      if NDWI > 0
non-water  if NDWI <= 0
unknown    if either band is missing, flagged, non-finite or negative,
           if green + NIR = 0, or if the quality class is not usable
```

The threshold 0 is a pre-registered engineering baseline. **Its accuracy in Estonia is
not established.**

Quality comes from the L2A scene classification (SCL, 20 m, each value applied to the
10 m cells it covers):

| SCL | Meaning | Use |
|---|---|---|
| 4, 5, 6 | Vegetation, not vegetated, water | Usable |
| 0, 1 | No data, saturated or defective | Unknown |
| 2, 3 | Dark or cast shadow, cloud shadow | Unknown |
| 7 | Unclassified | Unknown |
| 8, 9, 10 | Cloud, thin cirrus | Unknown |
| 11 | Snow or ice | Unknown |
| other | Not defined | Input rejected |

This is conservative. Dark water is sometimes labelled 2 or 7, so the rule may discard
real water. SCL class 6 is used only as "usable"; it never decides the water class.

Classification happens on the satellite's native UTM grid. Only the resulting classes
are resampled to the analysis grid, by nearest neighbour. Finer terrain data does not
improve the 10 m resolving power of the optical observation.

## Comparison of two dates

| Reference | Event | Result |
|---|---|---|
| Water | Water | Water detected on both dates |
| Non-water | Water | Newly detected water candidate |
| Water | Non-water | Water no longer detected |
| Non-water | Non-water | No water detected on either date |
| Unknown | Any | Insufficient comparison evidence |
| Any | Unknown | Insufficient comparison evidence |

"Candidate" is kept until independent evidence supports a stronger word.

## Eligibility gates

Coverage is counted in cells of the declared analysis area.

| Gate | Requirement |
|---|---|
| Each optical date | At least 80 % of cells classified (not unknown) |
| Both dates together | At least 70 % of cells classified on both dates |
| Terrain | At least 99 % of cells have a valid height |

These are engineering rules and say nothing about accuracy. If an optical gate fails,
the comparison is withheld everywhere in that scene pair, including at cells that look
valid. If the terrain gate fails, terrain is reported as unavailable.

Terrain uses the official 10 m DTM. An analysis cell takes the value of the DTM sample
whose cell contains the analysis cell's centre, without interpolation. The cell counts as
covered only if that sample is a valid height.

## Evidence categories

The conditions are tested in this order, and the first that holds decides.

| Category | Condition |
|---|---|
| Insufficient evidence | An optical gate fails, or either date is unknown at the cell |
| Limited evidence | Both optical gates pass and both dates are classified, but the class on at least one date changes when the threshold is −0.10 or +0.10 instead of 0 |
| Usable observation | Both optical gates pass, both dates are classified, and neither class changes at −0.10 or +0.10 |

"Usable" means the observation can be read. It is not a probability or an accuracy
statement, and no percentage confidence is given.

The alternative thresholds use the same strict comparison (water if NDWI > threshold) on the
same native grid, and are resampled together with the main class.

All threshold comparisons use offset-corrected digital numbers (band value plus its
offset), before division by the quantification value. NDWI is a ratio, so the result is
the same in theory, but dividing first adds rounding error: corrected counts of 1100 and
900 give exactly 0.10, while reflectances of 0.11 and 0.09 give 0.10000000000000002 in
64-bit arithmetic and would change the category. A value exactly on a threshold is not
above it. If the two bands ever have different quantification values, this rule does not
apply and the input is rejected.

## Gauge

The station value is shown with its date, meaning and distance from the location. It is
not interpolated across the city. Stage is converted to an absolute height only when the
station zero **and** its validity for that date are verified:

```text
height (m, EH2000) = station zero (m, EH2000) + stage (cm) / 100
```

Otherwise the conversion is refused. Gauge height is never subtracted from terrain
height to obtain a water depth.

### Open issue: Tartu station zero

- The station page gives a station zero of 29.77 m EH2000.
- The [agency's report of 17 February 2025](https://keskkonnaagentuur.ee/uudised/emajoe-veetase-tartu-linnas-viimase-13-aasta-korgeim)
  gives 243 cm together with 32.19 m. With the zero above, 243 cm is 32.20 m.
- A [public-broadcaster report](https://www.err.ee/1609608911/keskkonnaagentuur-andis-tartule-esimese-astme-uleujutusohu-hoiatuse)
  from the same week quotes the agency's critical level as 254 cm, or 32.31 m EH2000,
  which does match a zero of 29.77 m.

Rounding could explain the 1 cm difference, but this has not been confirmed. **Status: unresolved.** Real Tartu stages stay
gauge-relative until the station's datum history is confirmed.

## Building overlap

Overlap is the area shared by a building polygon and candidate cells. Touching an edge
gives zero area and is not overlap. Overlap with unknown cells is reported separately.
Overlap areas are calculated exactly and written to JSON as ordinary 64-bit numbers. For
areas up to 10 km² the JSON value is within 10⁻⁹ m² of the exact one. The text report
uses the exact area, rounds to the nearest 0.1 m² with an exact half going up, and shows a
smaller positive area as "less than 0.1 m2". Both
give the limited-evidence part and the remaining part separately, so that a very small part
is not lost inside a large one. The JSON tolerance covers arithmetic only and says nothing about how
accurately a building or water edge is mapped. Overlap does not show that a building
was flooded, entered by water, occupied, equipped or damaged.

## Wording the project does not use

- "flood risk", "flood probability" or "return period" for an observed-water result
- "flooded building" for a geometric overlap
- "dry" or "safe" for a non-water or unknown cell
- any accuracy figure without a holdout evaluation that supports it
