# Data sources and permissions

The inventory and permissions were checked against the providers' pages on 23 December
2026 and updated on 25 December 2026. Small official extracts have
been downloaded for private checks; none of them is in this repository or has been
redistributed, and the only product code that reads real data is the river command, which
uses a local copy of the river outline. See [Downloads so far](#downloads-so-far).

## Inventory

| Layer | Source | Known | Still to verify |
|---|---|---|---|
| River stage | [Environment Agency, Tartu station](https://www.ilmateenistus.ee/meist/vaatlusvork/tartu-kvissentali-hudromeetriajaam/) and [historical data](https://www.ilmateenistus.ee/siseveed/historical-data/?lang=en) | Position; station zero 29.77 m EH2000; levels counted from the station zero; daily series downloadable as CSV | Exact field definition, quality flags, ice observations, datum history |
| Terrain | [Land and Spatial Development Board, elevation data](https://geoportaal.maaruum.ee/eng/spatial-data/elevation-data-p308.html) | DTM grids of 1, 5, 10 and 25 m; EPSG:3301; EH2000; latest models from 2021–2024 laser scanning | Map sheet and flight date for the pilot; accuracy statement |
| Hydrography, land cover, buildings | [Estonian Topographic Database](https://geoportaal.maaruum.ee/eng/Spatial-Data/Estonian-Topographic-Database/Download-Topographic-Data-p618.html) | Free download, frequent updates; a bounded extract works for the river outline | Bounded extract for land cover and buildings, class definitions, building footprint semantics, edition, picture dates |
| Optical imagery | [Copernicus Sentinel-2 L2A](https://documentation.dataspace.copernicus.eu/Data/SentinelMissions/Sentinel2.html) | B03 and B08 at 10 m; reflectance scale changed with baseline 04.00 | Whether a qualifying pair exists; bounded access without charge |
| Radar imagery | Copernicus Sentinel-1 | Later, independent method | Entire processing chain |
| Hazard maps | Official Estonian flood-hazard maps | External comparison only | Scenario, vintage, reuse terms |

National files, such as the full 5 m terrain model, are out of scope. Only small
extracts are requested.

## Downloads so far

As of 25 December 2026, the following small official extracts have been downloaded for
private checks. None of them is in this repository or has been redistributed.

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
reference for judging results, and not used for the reserved year 2025. The `river` command
measures the map distance to it from a local copy, which needs
[its own manifest](#manifest-of-the-river-outline).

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
- Sentinel data: "Copernicus Sentinel data [year]", or "Contains modified Copernicus
  Sentinel data [year]" for derived output.

The licence of this repository's own code and fixtures is the owner's decision and has
not been made. External data is never covered by it.

## Manifest

Every dataset needs a complete manifest before processing. A missing field stops the
pipeline.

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

### Manifest of the river outline

The `river` command accepts only the extract described below. Save the outline file and this
text as a JSON file in the same folder, outside this repository. Replace the two values in
angle brackets by the size of the file in bytes, as a number without quotation marks, and by
its SHA-256 in lower-case hexadecimal digits. Change `file` if the outline has another name.
Correct every description that is not true of your copy. The program checks the size and the
SHA-256 on every run, and it checks that `data_kind`, `crs`, `units`, `retrieved_at`,
`edition`, `licence_url`, `attribution`, `query` and permission for local use are as shown.

```text
{
  "data_kind": "official_extract",
  "provider": "Republic of Estonia Land and Spatial Development Board",
  "title": "Estonian Topographic Database (ETAK), areas of flowing water",
  "edition": "unknown",
  "identifiers": "layer etak:e_203_vooluveekogu_a",
  "source_url": {"not_applicable": "see retrieval_method and query"},
  "retrieved_at": "2026-12-24",
  "observed_at": "unknown; the dates of the pictures behind the shapes are not given",
  "valid_range": "unknown; the shapes were edited in 2025 and 2026",
  "bounds": "query box in EPSG:3301: easting 658440 to 660440, northing 6473300 to 6475300",
  "native_resolution": "unknown; vector outline without a stated accuracy",
  "crs": "EPSG:3301",
  "vertical_reference": {"not_applicable": "a flat outline without heights"},
  "transformation": {"not_applicable": "used in the original coordinate system"},
  "units": "m",
  "quality_flags": "none examined",
  "missing_value": "an absent, nil or blank attribute has no value",
  "licence_url": "https://geoportaal.maaruum.ee/opendata-licence",
  "attribution": "Estonian Topographic Database (ETAK), Republic of Estonia Land and Spatial Development Board, extracted 24 December 2026",
  "permissions": {"use_locally": true, "redistribute_source": true, "publish_derived": true},
  "retrieval_method": "one WFS request, given in query",
  "processing_steps": "none; the file is kept as received",
  "software_versions": {"not_applicable": "the file is kept as received"},
  "limitations": "development use only; not observed water and not a reference for results",
  "verification_status": "size and SHA-256 are checked on every run; accuracy is not verified",
  "query": {
    "service": "WFS",
    "version": "2.0.0",
    "request": "GetFeature",
    "typenames": "etak:e_203_vooluveekogu_a",
    "bbox_northing_easting": [6473300, 658440, 6475300, 660440],
    "count": 1000
  },
  "file": "outline.xml",
  "bytes": <size in bytes>,
  "sha256": "<SHA-256>"
}
```
