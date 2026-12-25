# Limitations

## Now

- No satellite image has been opened. Official data has so far only been downloaded for
  private checks, except that the `river` command can read a local copy of the river outline.
- `locate` converts an actual place and reports whether it is in the
  [pilot square](architecture.md#pilot-region-frozen). The square is a project choice, not an
  official boundary. Inside it, the flood answer is always "insufficient evidence", because no
  gauge record and no historical flood outline has been accepted.
- `river` measures a distance on a map. Do not use it for questions about flooding.
  - Neither accuracy is known well: none is stated for the outline, and the position is
    accurate to about a metre at best.
  - The edition of the outline is unknown. Its shapes were edited in 2025 and 2026, so it is
    for development use only.
  - Only shapes named Emajõgi are used. A part of the river without that name would be missed.
  - The extract covers only the pilot square. If the river is farther away than the nearest
    side of the square, or if the extract is not complete, a nearer part could be missing.
    The answer then says "at most".
  - The rings of one polygon may not touch, not even at a single point. The usual standard
    allows that, so this program can refuse an outline that is otherwise valid.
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
