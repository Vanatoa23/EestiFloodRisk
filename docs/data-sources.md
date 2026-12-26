# Data sources and permissions

The inventory and permissions were checked against the providers' pages on 23 December
2026 and updated on 25 December 2026; the historical water tile was added on 26 December
2026. Small official extracts have been downloaded for private checks; none of them is in this
repository or has been redistributed. One command, `water-history`, is made to read real data: the
[historical water tile](#historical-water-tile), from a local copy. No other product code runs on
real data. See [Downloads so far](#downloads-so-far).

## Inventory

| Layer | Source | Known | Still to verify |
|---|---|---|---|
| River stage | [Environment Agency, Tartu station](https://www.ilmateenistus.ee/meist/vaatlusvork/tartu-kvissentali-hudromeetriajaam/) and [historical data](https://www.ilmateenistus.ee/siseveed/historical-data/?lang=en) | Position; station zero 29.77 m EH2000; levels counted from the station zero; daily series downloadable as CSV | Exact field definition, quality flags, ice observations, datum history |
| Terrain | [Land and Spatial Development Board, elevation data](https://geoportaal.maaruum.ee/eng/spatial-data/elevation-data-p308.html) | DTM grids of 1, 5, 10 and 25 m; EPSG:3301; EH2000; latest models from 2021–2024 laser scanning | Map sheet and flight date for the pilot; accuracy statement |
| Hydrography, land cover, buildings | [Estonian Topographic Database](https://geoportaal.maaruum.ee/eng/Spatial-Data/Estonian-Topographic-Database/Download-Topographic-Data-p618.html) | Free download, frequent updates; a bounded extract works for the river outline | Bounded extract for land cover and buildings, class definitions, building footprint semantics, edition, picture dates |
| Optical imagery | [Copernicus Sentinel-2 L2A](https://documentation.dataspace.copernicus.eu/Data/SentinelMissions/Sentinel2.html) | B03 and B08 at 10 m; reflectance scale changed with baseline 04.00 | Whether a qualifying pair exists; bounded access without charge |
| Historical water | [JRC Global Surface Water v1.5, occurrence](#historical-water-tile) | How often water was observed, March 1984 to December 2024; 0.00025 degree cells; EPSG:4326 | Accuracy in Estonia |
| Radar imagery | Copernicus Sentinel-1 | Later, independent method | Entire processing chain |
| Hazard maps | Official Estonian flood-hazard maps | External comparison only | Scenario, vintage, reuse terms |

National files, such as the full 5 m terrain model, are out of scope. Only small
extracts are requested. The historical water tile is the one exception.

## Historical water tile

| Property | Value |
|---|---|
| Dataset | JRC Global Surface Water, edition v1.5, layer "occurrence", March 1984 to December 2024 |
| Tile | 20E_60N, 58,922,360 bytes |
| Address | <https://s3.waw4-1.cloudferro.com/swift/v1/global-surface-water/download2024/Aggregated/VER1-5/occurrence/occurrence_20E_60N_v1_5_2024.tif> |
| SHA-256 | `69bb2c6ea7f0ebb815b9d3fa3c29ba593f2cc430f9ca6615f7c8650190c50881`. This is the project's own record; the publisher gave no checksum |
| Last changed by the publisher | 10 November 2026, 14:42:13 GMT |
| Values | 0: no water recorded. 1 to 100: water recorded, in percent. 255: no data. Any other value is refused |
| Meaning and terms | [Data Users Guide v5](https://storage.googleapis.com/water-world/downloads_ancillary/DataUsersGuidev2024_v.5.pdf): method on page 3, values on page 4, ice on page 7, terms on page 18 |
| Terms | Free of charge, without restriction of use, with acknowledgement of the source |
| Attribution | Source: EC JRC/Google |
| Citation | Pekel et al. (2016), Nature 540, 418-422, doi:10.1038/nature20584 |

The tile and its manifest are kept outside this repository, and no value from it is published
here. The tests use invented files only.

`water-history` needs a manifest: a UTF-8 JSON file of at most 16 KiB with exactly these fields.

| Field | Value |
|---|---|
| `manifest_version` | 1 |
| `path` | Absolute path of the local tile |
| `bytes` | Size of the tile |
| `sha256` | SHA-256 of the tile, 64 hexadecimal digits |
| `source_url` | The address above |
| `edition` | `v1.5` |
| `retrieved_at` | Date of the download, as YYYY-MM-DD |

The program stops if the size or the digest of the file differs from the manifest. If they match but
the file is not the tile in the table above, the answer starts with a warning.

## Downloads so far

As of 25 December 2026, the following small official extracts have been downloaded for
private checks. None of them is in this repository or has been redistributed. The
[historical water tile](#historical-water-tile) is held separately and is described above.

| What | Source | Downloaded | Used for |
|---|---|---|---|
| Hourly mean gauge levels at the Tartu station, 1 February 2025 | Environment Agency, "Hüdroloogiliste seireandmete aegread" | 23 December 2026 | Checking the source. 2025 is the year reserved for testing, so this is stated openly; the readings are not used for any choice |
| Hourly gauge series at the Tartu station: for 20 January and 10 April 2024, the mean, lowest and highest values of level, flow and water temperature; for 2024 from 1 January to the first hour of 31 December (UTC), mean levels only | Environment Agency, "Hüdroloogiliste seireandmete aegread" | 24 December 2026 | Learning what the series contain, and checking completeness, format and the time a daily mean covers |
| Daily gauge levels for 2024 at the Tartu station | Environment Agency, "Ajaloolised vaatlusandmed" | 24 December 2026 | With the hourly levels, checking completeness, format and the time a daily mean covers. The program that reads them has not been accepted, so they are not in use |
| 10 m terrain model: the pilot square and a small area in the open sea | Land and Spatial Development Board, elevation data | 24 December 2026 | Checking format and position, and how places without data are marked. How missing values are marked inside the covered area is still unknown, so no terrain result is derived |
| Outline of the Emajõgi in Tartu | Land and Spatial Development Board, Estonian Topographic Database, areas of flowing water | 24 December 2026 | See the river outline paragraph below |
| Map sheet index | Land and Spatial Development Board | 24 December 2026 | Finding the sheets and flight years for the pilot square |
| Ice readings for March to June 2023 and 2024 along the river, and two counts of readings near Tartu without dates | Environment Agency public inland-ice map | 24 December 2026 | Read to see what the source holds; not used further. The counts cover every year, so also 2025, but showed no dates or values |
| Yearbooks: hydrological yearbooks 2014, 2019 and 2021 to 2024, and bog yearbooks 2021, 2022 and 2024 | Environment Agency yearbooks | 24 December 2026 | Reading ice dates and the station zero. The 2025 yearbook was downloaded by mistake and deleted unread; only its title and two word counts were seen |

Not downloaded: satellite images (no satellite image has been downloaded or opened),
buildings, land cover and hazard maps. No flood, water or depth result was made from any
of the downloads.

The river outline comes from the Estonian Topographic Database (ETAK) of the Republic of
Estonia Land and Spatial Development Board, extracted 24 December 2026. Licence:
<https://geoportaal.maaruum.ee/opendata-licence>. Attribution line: "Estonian
Topographic Database (ETAK), Republic of Estonia Land and Spatial Development Board,
extracted 24 December 2026". The edition is unknown because the service gives no edition
number, and the dates of the pictures behind it are unknown. Its shapes were edited in
2025 and 2026, so it is for development use only: it is not observed water, not a
reference for judging results, and not used for the reserved year 2025.

The permission table below gives the reuse terms for every download. No reuse terms were
found for the map sheet index. For the inland-ice map only a general statement was found,
and it is not clear that it covers the ice readings. Both were read privately on 24
December 2026 and are not used again until the terms are settled.

## Permission decisions

Three questions are decided separately for each dataset.

| Dataset | Use locally | Redistribute source data | Publish derived output | Basis |
|---|---|---|---|---|
| Topographic database | Yes | Yes, with attribution and licence link | Yes, with attribution and licence link; the licence keeps applying to the provider's data inside a combined product | [Open data licence, 1 January 2025](https://geoportaal.maaruum.ee/opendata-licence) |
| Elevation data | Yes | Unresolved | Unresolved | The elevation page points to an open data licence, but the licence text defines its object as the topographic database while also giving elevation attribution examples. Scope to be confirmed. |
| Map sheet index | Unresolved | Unresolved | Unresolved | No reuse terms were found on its download page |
| Sentinel-1 and Sentinel-2 | Yes | Yes, with notice | Yes, with notice | [Legal notice on Sentinel data](https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice) |
| River stage, historical daily series and hourly series | Yes | Yes, with attribution | Yes, with attribution | [Hydrological monitoring dataset](https://keskkonnaportaal.ee/et/avaandmed/hudroloogilise-seire-andmestik), listed under CC BY 4.0 |
| Yearbooks, hydrological and bog | Yes | Yes, with attribution | Yes, with attribution | [Hydrological monitoring dataset](https://keskkonnaportaal.ee/et/avaandmed/hudroloogilise-seire-andmestik), which lists yearbooks under CC BY 4.0; the online yearbook pages themselves carry no licence note |
| Ice observations | Unresolved | Unresolved | Unresolved | The [service description](https://jaakaart.envir.ee/geoserver/wfs?service=WFS&version=2.0.0&request=GetCapabilities) of the inland-ice map puts layers without terms of their own under CC BY 4.0, but it looks unmaintained and some readings come from volunteers, so it is not clear that this covers them; station ice observations have not been examined; daily coverage of the reach is not verified |
| Historical water tile | Yes, with acknowledgement | Unresolved | Unresolved | [Data Users Guide v5](https://storage.googleapis.com/water-world/downloads_ancillary/DataUsersGuidev2024_v.5.pdf), page 18: free of charge, without restriction of use, with acknowledgement. This project neither shares the tile nor publishes values from it, so the other two questions have not been decided |
| Hazard maps | Unresolved | Unresolved | Unresolved | Not yet examined |

"Unresolved" counts as "no". The decision is checked at each step it governs: before
processing, before source data is shared, and before a derived result is published.
Unresolved data stays out of this repository. This table is a working
reading of the terms, not legal advice.

Required notices:

- Land and Spatial Development Board data: licensor, dataset title and data or extraction
  date, plus the licence link whenever the data or a product containing it is published.
  The licensor may ask in writing for the source reference to be removed. The project must
  then remove it from everything it publishes or redistributes.
- River stage and yearbooks: Estonian Environment Agency, dataset title, extraction date,
  a link to CC BY 4.0 and a note of any changes made.
- Historical water tile: "Source: EC JRC/Google", with the citation above.
- Sentinel data: "Copernicus Sentinel data [year]", or "Contains modified Copernicus
  Sentinel data [year]" for derived output.

The licence of this repository's own code and fixtures is the owner's decision and has
not been made. External data is never covered by it.

## Manifest

Every dataset of the date comparison needs a complete manifest before processing. A missing
field stops the pipeline. The historical water tile has its own shorter
[manifest](#historical-water-tile).

| Group | Fields |
|---|---|
| Identity | provider, title, edition, source URL, exact product and file identifiers |
| Time | retrieval time, observation time, valid range |
| Space | bounds, native resolution, CRS, vertical reference, transformation |
| Values | units, quality flags, missing-value convention |
| Permission | licence URL, attribution, the three decisions above |
| Processing | retrieval method including the exact query, processing steps, software versions |
| Status | known limitations, verification status |

A field that does not apply is recorded as "not applicable" with a reason, not omitted.
Integrity digests of external source files and the saved catalogue response are kept
privately with the raw data.

Every completed search for an observation pair has a public selection record that needs no
account to read, whether or not a pair was found. It holds exact product identifiers and
editions, the checksums the provider itself publishes, the catalogue query and its date,
every acquisition considered, the values each condition was judged on, and the reason for
each exclusion. Where terms do not allow a value to be published, the record says how to
obtain it from the source. A reader can repeat the selection from it. What the reader cannot do
is compare their files with this project's own digests, or detect that a provider changed
a catalogue without notice. That limit is stated with the result.
