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

## Of the portfolio workbook

- **Synthetic only.** Every probability comes from an invented file. No real portfolio has been
  processed, and no real probability source exists here.
- **Size.** At most 40,000 data rows, 2,000,000 cells (rows times columns of every sheet, with
  the 30 added columns) and 20 MB. A larger workbook is refused, never cut.
- **Refused features.** Macros, charts, images, comments, pivot tables, external links, custom
  document properties and sensitivity labels, text with mixed formatting inside a cell, dynamic
  arrays, sparklines and some newer validation and formatting rules. Real bank files often hold
  some of these. A file saved by LibreOffice can hold empty parts of this kind.
- **Excel.** The tests use generated files. No result has been opened in Excel yet.
- **Changed on purpose, with a warning.** Saved formula results are removed and calculated again
  on opening. The calculation chain, printer settings, thumbnails and "ignored error" marks are
  dropped. Numbers with more than 17 digits are rounded. Formulas that refer to a whole row now
  include the added columns.
- **Dropped without a warning.** Excel's marks of the last save: revision numbers, program name
  and version, the saved folder path, feature lists, recently used colours and the saving time.
  From the file properties also Company, Manager, the template, the total editing time and the
  other fields of `docProps/app.xml`. Title, subject, author, keywords, category and comments are
  kept. A workbook with a base address for its links (`HyperlinkBase`) is refused, because its
  relative links would lead elsewhere.
- **Shared formulas.** Excel can store a filled-down formula once for many cells. The output has
  the full formula in every cell. If the program cannot tell for certain what Excel shows in a
  cell, the workbook is refused. This applies, for example, to a reference that would leave the
  sheet, a range whose corners would change places, and references to table columns.
- **Matching is exact.** Only capital letters and spaces are ignored: `Tartu` is not
  `Tartu linn`.
- **An average is not a building.** A municipality, county or national value describes a random
  building of that area. The report gives averages of rows, not a portfolio loss or a joint
  probability.

## Do not use it for

Emergency decisions, warnings, insurance, property valuation, construction or navigation.
For warnings, follow the Estonian Environment Agency and the Rescue Board.
