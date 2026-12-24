# Data sources and permissions

Checked on 23 and 24 December 2026 against the providers' pages. The program can read one
external dataset, the water level at the Tartu station. **No downloaded data is stored in
this repository.** The tests use invented values.

## Inventory

| Layer | Source | Known | Still to verify |
|---|---|---|---|
| River stage | [Environment Agency, Tartu station](https://www.ilmateenistus.ee/meist/vaatlusvork/tartu-kvissentali-hudromeetriajaam/) and [historical data](https://www.ilmateenistus.ee/siseveed/historical-data/?lang=en) | Position; station zero 29.77 m EH2000; levels counted from the station zero; hourly and daily means, see [below](#river-stage-at-tartu) | When the station zero was set or changed; whether the hourly values of a year have had their final check; ice observations |
| Terrain | [Land and Spatial Development Board, elevation data](https://geoportaal.maaruum.ee/eng/spatial-data/elevation-data-p308.html) | DTM grids of 1, 5, 10 and 25 m; EPSG:3301; EH2000; latest models from 2021–2024 laser scanning | Map sheet and flight date for the pilot; accuracy statement |
| Hydrography, land cover, buildings | [Estonian Topographic Database](https://geoportaal.maaruum.ee/eng/Spatial-Data/Estonian-Topographic-Database/Download-Topographic-Data-p618.html) | Free download, frequent updates | Bounded extract method, class definitions, building footprint semantics |
| Optical imagery | [Copernicus Sentinel-2 L2A](https://documentation.dataspace.copernicus.eu/Data/SentinelMissions/Sentinel2.html) | B03 and B08 at 10 m; reflectance scale changed with baseline 04.00 | Whether a qualifying pair exists; bounded access without charge |
| Radar imagery | Copernicus Sentinel-1 | Later, independent method | Entire processing chain |
| Hazard maps | Official Estonian flood-hazard maps | External comparison only | Scenario, vintage, reuse terms |

National files, such as the full 5 m terrain model, are out of scope. Only small
extracts will be requested.

## River stage at Tartu

The [dataset page](https://keskkonnaportaal.ee/et/avaandmed/hudroloogilise-seire-andmestik)
lists both series under CC BY 4.0.

| | Hourly | Daily |
|---|---|---|
| Dataset | Hüdroloogiliste seireandmete aegread | Ajaloolised vaatlusandmed |
| Meaning | Mean of one hour (`WL avg`), defined in the [data description](https://keskkonnaportaal.ee/et/avaandmed/hudroloogilise-seire-andmestik/hudroloogilise-seire-andmestiku-kirjeldus) | Mean of one day, as labelled in the agency's [chart](https://www.ilmateenistus.ee/siseveed/ajaloolised-vaatlusandmed/) |
| Unit in the source | Centimetres | Metres, to the centimetre |
| Counted from | Not stated. The station's own zero, inferred from the match with the daily series | The station's own zero |
| Time | UTC and Estonian time in every row | A date, with no stated day boundary |
| Quality flags | None. The agency says that checked values replace the first ones after the year ends, but not whether this has happened | `UNCHECKED` and `OUTLIER` |
| Station in the answer | Yes | No, only in the request |

What the program does with them:

- Both series are given in centimetres above the station zero, beside the source value.
- A missing reading is listed as missing. It is never filled in or shown as zero.
- An `UNCHECKED` value is kept and marked. An `OUTLIER` value is withheld and counted. The
  agency's own CSV download leaves such rows out without saying so.
- An answer is used only if it proves that it is complete, by one exact length or by complete
  HTTP chunks. Every other form is refused, even a valid but unusual one.
- Anything unexpected stops the reading: another station, unit, column or flag, a repeated
  time, or a local time that does not fit Estonian summer time.
- No height above sea level is given while the station zero is an
  [open issue](scientific-method.md#open-issue-tartu-station-zero).

**When a day begins.** The agency does not say. In 2024 the daily value was never more than
0.5 cm away from the mean of the 24 hourly values stamped 01:00 to 24:00 UTC, which is what
rounding to the centimetre allows. The comparison covers 365 days:

- 121 days from March to June, on which the pattern was found
- 242 days for which it was then predicted, before their hourly values were fetched
- 29 February and 30 June, partly seen in the first download and so checked separately

31 December was left out, because its last hour belongs to 2025. Days counted in Estonian
time are further away than 0.5 cm on at least 77 days. This was seen at one station in one
year and is not an official definition. Which date an image belongs to will be settled before
any image is chosen. Sentinel-2 passes near midday, when both ways of counting give the same
date.

## Permission decisions

Three questions are decided separately for each dataset.

| Dataset | Use locally | Redistribute source data | Publish derived output | Basis |
|---|---|---|---|---|
| Topographic database | Yes | Yes, with attribution and licence link | Yes, with attribution and licence link; the licence keeps applying to the provider's data inside a combined product | [Open data licence, 1 January 2025](https://geoportaal.maaruum.ee/opendata-licence) |
| Elevation data | Yes | Unresolved | Unresolved | The elevation page points to an open data licence, but the licence text defines its object as the topographic database while also giving elevation attribution examples. Scope to be confirmed. |
| Sentinel-1 and Sentinel-2 | Yes | Yes, with notice | Yes, with notice | [Legal notice on Sentinel data](https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice) |
| River stage, historical daily series | Yes | Yes, with attribution | Yes, with attribution | [Hydrological monitoring dataset](https://keskkonnaportaal.ee/et/avaandmed/hudroloogilise-seire-andmestik), listed under CC BY 4.0 |
| Ice observations | Unresolved | Unresolved | Unresolved | Candidates: station ice observations and the hydrological yearbooks in the same catalogue. Daily coverage of the reach and terms are not verified |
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
- River stage: Estonian Environment Agency, dataset title, extraction date, a link to CC BY
  4.0 and a note of any changes made.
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
