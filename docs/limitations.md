# Limitations

## Now

- No satellite image has been opened, and official data has so far only been downloaded
  for private checks.
- `locate` converts an actual place and reports whether it is in the
  [pilot square](architecture.md#pilot-region-frozen). The square is a project choice, not an
  official boundary. Inside it, the flood answer is always "insufficient evidence", because no
  gauge record and no historical flood outline has been accepted.
- The demonstration uses a 4 × 4 grid of invented values. It tests the arithmetic and the
  refusal rules, not real imagery, coordinate conversion or resampling.
- The accuracy of the water rule in Estonia is unknown.
- No qualifying Sentinel-2 pair for Tartu has been confirmed.
- Under the [proposed ice rule](validation.md#proposed-amendment-contract-version-20-not-in-use), no
  observation pair can be selected yet, because the gauge stage series has not been accepted
  for use and the list of ice sources is not published.
- The Tartu station zero has an unresolved 1 cm inconsistency.
- Redistribution terms for elevation data and the source of ice observations are
  unresolved. Without ice observations no real pair can qualify.

## Official hazard maps

The `hazard` command is switched off, and its reader has never met a real answer from the
service. It follows the published standards, so the first real answers may all be refused. When it
is switched on, these limits apply:

- NO_DETERMINATION means no published polygon was found at this point. It does not mean the place
  is safe or cannot flood.
- SOURCE_UNAVAILABLE means the source gave no usable answer. It is not a result about this place.
- Positional accuracy is not stated. The distance to the nearest edge says nothing about accuracy.
- Defence treatment is not verified.
- The edition is shown as stated by the publisher. Whether it is the current one is not verified.
- The answer is not an observed flood, a building prediction or an annual loss.
- Whether the published maps cover a place is not known.
- A shape whose outline crosses itself is not detected. What counts as inside it follows the
  even-odd rule and may not be what the publisher meant.
- One unusable shape or incomplete answer makes the whole layer unavailable, even if another shape
  contains the point.
- A live request would tell the service which 100 m cell the place is in.

## Of the method, even with real data

- **Not a probability.** Water seen on one date says nothing about how often it occurs.
- **Timing.** A satellite sees one moment and may miss the peak.
- **Cloud, snow and ice.** Affected cells are unknown. High water during ice or cloud may
  leave no usable observation at all.
- **Vegetation.** Water under trees, reeds or bushes is usually missed.
- **Towns.** Shadows and dark roofs can look like water, and narrow streets are smaller
  than a 10 m cell.
- **Mixed cells.** Banks combine water and land in one value. Small position errors
  between dates can create false change there.
- **Quality mask.** The scene classification has its own errors. The rule prefers
  discarding a valid cell to accepting a bad one.
- **Gauge.** One station describes its own location, not the whole city.
- **Buildings.** Overlap is geometry between a footprint and a 10 m cell. It says nothing
  about water indoors, damage, use or value.
- **Dates of sources.** Terrain, buildings and imagery come from different years.

## Do not use it for

Emergency decisions, warnings, insurance, property valuation, construction or navigation.
For warnings, follow the Estonian Environment Agency and the Rescue Board.
