# Limitations

## Now

- No satellite image has been opened, and official data has so far only been downloaded
  for private checks.
- `locate` converts an actual place and reports whether it is in the
  [pilot square](architecture.md#pilot-region-frozen). The square is a project choice, not an
  official boundary. Inside it, the flood answer is always "insufficient evidence", because no
  gauge record and no historical flood outline has been accepted.
- `water-history` reports what a published dataset recorded around an actual place. See
  [below](#of-the-historical-water-command).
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

## Of the historical water command

`water-history` shows JRC Global Surface Water v1.5 occurrence, March 1984 to December 2024. It is
historical observed water only. It is not a hazard map, a forecast, a probability of flooding, a
depth, a damage estimate or a statement of safety. Every answer carries these notes:

- This is historical observed water, not flood risk, a forecast or a probability of flooding.
- It does not separate floods from permanent or seasonal water.
- A percentage is a long-term average over months with valid satellite observations, not a share
  of years.
- Ice and cloud leave no valid observation, so floods can be missing.
- A value of 0 does not prove that the ground was never under water.
- Positions can be wrong by one 30 m cell or more, so the surrounding cells matter too.
- Landsat Collection 1 is used to 2021 and Collection 2 after that, with a position offset between
  them.

Also:

- The tests use synthetic files only, and show that the program reads those faithfully. They do not
  show that it reads the real tile correctly. The accuracy of the dataset in Estonia has not been
  checked.
- Any file with a matching manifest is read. If it is not the tile recorded in
  [data sources](data-sources.md#historical-water-tile), the answer says that its values are not
  JRC results.
- The area is a box, longitude 21.5 to 28.3 and latitude 57.4 to 59.9. It is not a border and
  includes places outside Estonia.
- A mapped network drive or a redirected folder is not recognised. Keep the tile on a local disk.

## Do not use it for

Emergency decisions, warnings, insurance, property valuation, construction or navigation.
For warnings, follow the Estonian Environment Agency and the Rescue Board.
