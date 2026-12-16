# Built-in datasets

The Open Geo Service ships with built-in data sources for commonly requested climate and population data. Each one describes an upstream dataset and the rules for downloading, transforming, and syncing it. They are available in every instance.

CHIRPS v3, WorldPop and Overture Maps work out of the box. The others read from providers that need a free account and key, set as environment variables: see [Data source credentials](credentials.md). The **Credentials** row of each data source's table says whether it needs one.

To ingest a built-in dataset for your configured extent, see the [API reference](managed_data_api_guide.md). To add datasets beyond these, see [Adding custom datasets](adding_custom_datasets.md).

---

## ERA5-Land — temperature and precipitation

ERA5-Land provides temperature, precipitation, dewpoint and relative humidity at daily and monthly resolution. Days and months run in UTC+0; the `utc_offset_hours` setting in `geoservice.yaml` is not applied to them yet.

See **[ERA5-Land datasets](era5_land_datasets.md)** for the full reference, including dataset IDs, coverage, lag times, credentials, and guidance on choosing the right dataset for your use case.

---

## ERA5-Heat — thermal comfort index (UTCI, daily)

| Property               | Value                                                                                                            |
| ---------------------- | ---------------------------------------------------------------------------------------------------------------- |
| **Dataset ID**         | `era5heat_utci_daily`                                                                                            |
| **Variable**           | `utci`                                                                                                           |
| **Units**              | °C                                                                                                               |
| **Period**             | Daily                                                                                                            |
| **Spatial coverage**   | Global                                                                                                           |
| **Spatial resolution** | 0.25° (~28 km)                                                                                                   |
| **Record start**       | 1940-01-02                                                                                                       |
| **Source**             | [CDS ERA5-Heat (derived-utci-historical)](https://cds.climate.copernicus.eu/datasets/derived-utci-historical?tab=overview) |
| **Credentials**        | 1. Free provider key, see [Data source credentials](credentials.md)<br>2. Accept the licence on the [dataset's download page](https://cds.climate.copernicus.eu/datasets/derived-utci-historical?tab=download) |

The Universal Thermal Climate Index: how hot or cold the outdoors feels to the body, from air temperature, humidity, wind and radiation. The daily mean is averaged from the hourly values of the UTC calendar day. `era5heat_utci_daily_max` and `era5heat_utci_daily_min` are the same, with the daily maximum and minimum.

**Sync behaviour** — new days are appended as the source publishes them, about five days behind. Recent days are the intermediate product, computed from ECMWF's preliminary ERA5T, and are replaced by the consolidated product from final ERA5 later. Each template declares `sync.refresh_after: P4M`, so a sync fetches a day again once, four months after it, when its final values are out. See [Preliminary periods](architecture.md#preliminary-periods). A store ingested before this existed takes its preliminary days as final; ingest it again to have them replaced.

---

## CHIRPS v3 — where the data is read from

All three CHIRPS3 datasets are read from [dynamical.org](https://dynamical.org/catalog/ucsb-chc-chirps-analysis-final/), which republishes the Climate Hazards Center's final and preliminary daily products as Icechunk Zarr stores on AWS Open Data. It updates daily and adds no delay to CHC's own releases. The values are CHC's, rounded in their least significant bits for compression: they differ from CHC's GeoTIFFs by well under 0.1 mm.

---

## CHIRPS v3 — daily precipitation

| Property               | Value                                              |
| ---------------------- | -------------------------------------------------- |
| **Dataset ID**         | `chirps3_precipitation_daily`                      |
| **Variable**           | `precip`                                           |
| **Units**              | mm                                                 |
| **Period**             | Daily                                              |
| **Spatial coverage**   | Global land, 60°S–60°N                             |
| **Spatial resolution** | ~5 km                                              |
| **Record start**       | 1981-01-01                                         |
| **Source**             | [CHIRPS v3, via dynamical.org](https://dynamical.org/catalog/ucsb-chc-chirps-analysis-final/) |
| **Credentials**        | None |

CHIRPS (Climate Hazards Group InfraRed Precipitation with Station data) v3 is a quasi-global daily precipitation dataset merging satellite thermal infrared imagery with station observations. It is widely used for drought monitoring, food security analysis, and WASH planning in low- and middle-income countries.

**Sync behaviour** — new data is ingested incrementally as it becomes available. The final product is published a month at a time, two to three weeks after the month ends, so the current month is never present. For the current month, use the preliminary dataset below.

**Transforms** — the source is a rate in kg m⁻² s⁻¹ (mm/s); each day is stored as its total in mm.

---

## CHIRPS v3 — preliminary daily precipitation

| Property               | Value                                                                              |
| ---------------------- | ---------------------------------------------------------------------------------- |
| **Dataset ID**         | `chirps3_precipitation_daily_prelim`                                               |
| **Variable**           | `precip`                                                                           |
| **Units**              | mm                                                                                 |
| **Period**             | Daily                                                                              |
| **Spatial coverage**   | Global land, 60°S–60°N                                                             |
| **Spatial resolution** | ~5 km                                                                              |
| **Record start**       | 2025-01-01                                                                         |
| **Source**             | [CHIRPS v3 preliminary, via dynamical.org](https://dynamical.org/catalog/ucsb-chc-chirps-analysis-preliminary/) |
| **Credentials**        | None |

Daily rainfall a few days after it falls, including the current month, for in-season monitoring. It is satellite-only, without the station blending of the final product, and **provisional**: the final daily dataset replaces these values a month or so later.

It is a separate dataset from `chirps3_precipitation_daily` on purpose. A store holding both would rewrite its own history when the final values arrive, with nothing to say which values were provisional. A client wanting a continuous series uses the final dataset up to its last month and the preliminary one after it.

**Sync behaviour** — new days are ingested as they appear, typically 4–5 days after they fall.

**Preliminary first, final later, in DHIS2** — push both datasets to the same data element. The DHIS2 export imports with `CREATE_AND_UPDATE`, so a value for an org unit and period that already exists is overwritten:

1. Daily, push `chirps3_precipitation_daily_prelim` for the days after the final dataset's last date, so a late run never puts provisional values back over final ones.
2. When the final product publishes a month, push `chirps3_precipitation_daily` for that month; its values replace the preliminary ones.

DHIS2 then holds the best value available for each day. It does not show which values are still provisional; to mark them, push the preliminary dataset with its own attribute option combo or data element instead, which gives up the overwrite.

---

## CHIRPS v3 — monthly precipitation

| Property               | Value                                              |
| ---------------------- | -------------------------------------------------- |
| **Dataset ID**         | `chirps3_precipitation_monthly`                    |
| **Variable**           | `precip`                                           |
| **Units**              | mm                                                 |
| **Period**             | Monthly                                            |
| **Spatial coverage**   | Global land, 60°S–60°N                             |
| **Spatial resolution** | ~5 km                                              |
| **Record start**       | 1981-01                                            |
| **Source**             | [CHIRPS v3, via dynamical.org](https://dynamical.org/catalog/ucsb-chc-chirps-analysis-final/) |
| **Credentials**        | None |

Monthly CHIRPS precipitation, computed from the final daily product. Prefer it over the daily dataset when you only need monthly values: the stored dataset is roughly 30× smaller, and drought indices such as SPI and SPEI are conventionally computed monthly.

**Sync behaviour** — a month is ingested once the final daily product covers all of it, two to three weeks after it ends.

**Transforms** — each month is the sum of its daily totals in mm, which equals CHC's own monthly total. Every precipitation dataset, normal and absolute anomaly is a total in mm, so they combine directly. xclim's drought indices take a rate instead: see [Precipitation totals and rates](climate_indices.md#precipitation-totals-and-rates).

---

## WorldPop Global2 — total population (yearly)

| Property               | Value                                                                |
| ---------------------- | -------------------------------------------------------------------- |
| **Dataset ID**         | `worldpop_population_global2_100m`                                   |
| **Variable**           | `pop_total`                                                          |
| **Units**              | people                                                               |
| **Period**             | Yearly                                                               |
| **Spatial coverage**   | Global                                                               |
| **Spatial resolution** | ~100 m                                                               |
| **Record start**       | 2015                                                                 |
| **Record end**         | 2030                                                                 |
| **Source**             | [WorldPop Global2](https://hub.worldpop.org/project/categories?id=3) |
| **Credentials**        | None |

WorldPop Global2 provides gridded population estimates and projections at 100 m resolution. Each raster year represents estimated residential population counts. Years up to and including the present are backward-modelled estimates; years beyond the present are forward projections.

**Sync behaviour** — population data is released year by year, not as a continuous stream. The API uses a `release`-kind sync that checks each calendar year separately. Future years (projections) are also requestable, since the underlying data covers through 2030.

**Transforms** — none applied; values are stored as received (population counts per pixel).

---

## NOAA GEFS — 35-day ensemble forecast

| Property               | Value                                                                              |
| ---------------------- | ---------------------------------------------------------------------------------- |
| **Dataset IDs**        | `gefs_temperature_forecast`, `gefs_precipitation_forecast`                          |
| **Variables**          | `temperature_2m`, `precipitation_surface`                                           |
| **Units**              | °C, mm/day                                                                          |
| **Period**             | Daily, up to 35 days ahead                                                          |
| **Spatial coverage**   | Global                                                                              |
| **Spatial resolution** | 0.25° (~28 km)                                                                      |
| **Record start**       | 2020-10-01                                                                          |
| **Source**             | [NOAA GEFS via dynamical.org](https://dynamical.org/catalog/noaa-gefs-forecast-35-day/) |

A 31-member ensemble forecast, issued daily. Unlike every other built-in dataset these are
**forecast cubes**: two temporal axes rather than one, so the archive keeps what each past run
predicted instead of overwriting it. See [Forecast datasets](adding_custom_datasets.md#forecast-datasets-two-temporal-axes)
for the shape and what it means for coverage and sync.

**Ensemble spread** — members are reduced to the 10th, 50th and 90th percentiles on a `quantile`
axis, rather than to a single mean. The spread is most of what an ensemble forecast is for: a
median of 2 mm with a 90th percentile of 40 mm is a different decision from one with a 90th
percentile of 3 mm.

**Transforms** — upstream steps are 3-hourly, widening to 6-hourly partway through the run, so
they are aggregated to whole forecast days; a trailing day the run does not fully cover is
dropped rather than reported short. Precipitation arrives as an average rate in `kg m-2 s-1` and
is integrated over the day to give a total in mm.

Requires no credentials, which makes this the easiest way to see forecast handling end to end.

---

## C3S seasonal forecast — temperature and precipitation anomalies

| Property               | Value                                                                                       |
| ---------------------- | ------------------------------------------------------------------------------------------- |
| **Dataset IDs**        | `c3s_seasonal_temperature_anomaly`, `c3s_seasonal_precipitation_anomaly`                     |
| **Variables**          | `t2a`, `tpara`                                                                               |
| **Units**              | °C (anomaly), mm/day (anomaly)                                                               |
| **Period**             | Monthly, up to 6 months ahead                                                                |
| **Spatial coverage**   | Global                                                                                       |
| **Spatial resolution** | 1° (~110 km)                                                                                 |
| **Record start**       | 2017-01                                                                                      |
| **Source**             | [C3S seasonal forecast anomalies](https://cds.climate.copernicus.eu/datasets/seasonal-postprocessed-single-levels) |

A 51-member seasonal forecast from ECMWF SEAS5.1, issued once a month and reaching six months
ahead. Like the GEFS dataset these are **forecast cubes**, but the lead is counted in *months*
rather than days.

**Anomalies rather than absolute values** — at 1° a forecast of absolute temperature carries model
bias that has to be removed before the number means anything locally. C3S publishes the anomaly
against the system's own 1993–2016 hindcast climatology, which is both the bias-corrected quantity
and the one a planner acts on: "1.4 °C warmer than normal in October" is actionable in a way that
"23.4 °C at 1°" is not.

**Ensemble spread** — reduced to the 10th, 50th and 90th percentiles. Real-time runs carry 51
members while hindcasts carry 25; quantiles mean the same thing either side of that change, where
a member index would not.

**Credentials** — needs a CDS account, the same `~/.cdsapirc` or `CDSAPI_URL` / `CDSAPI_KEY` as
the ERA5-Land datasets. Real-time runs publish on the 6th of the month for ECMWF (the 10th for
other centres), so a sync run earlier in the month finds nothing new.

**Resolution caveat** — 1° is a handful of cells for a country the size of Malawi. Sound for a
national seasonal outlook, not for district-level maps.

---

## ESA CCI / C3S — land cover class (yearly)

| Property               | Value                                                                 |
| ---------------------- | --------------------------------------------------------------------- |
| **Dataset ID**         | `esacci_landcover_class_yearly`                                       |
| **Variable**           | `lccs_class`                                                          |
| **Units**              | dimensionless class codes                                             |
| **Period**             | Yearly                                                                |
| **Spatial coverage**   | Global                                                                |
| **Spatial resolution** | 300 m                                                                 |
| **Record start**       | 1992                                                                  |
| **Record end**         | Currently 2022; available years are discovered from the CDS catalogue |
| **Source**             | [ESA CCI / C3S land cover](https://cds.climate.copernicus.eu/datasets/satellite-land-cover) |
| **Credentials**        | 1. Free provider key, see [Data source credentials](credentials.md)<br>2. Accept the licence on the [dataset's download page](https://cds.climate.copernicus.eu/datasets/satellite-land-cover?tab=download) |

Each yearly raster contains the ESA CCI / C3S land-cover map in its 37 Land Cover Classification
System (LCCS) classes. This is a categorical dataset which uses categorical **mode**
resampling when building overviews rather than averaging the class codes. The no-data code (0) is
stored as missing data.

**Availability and sync** — the plugin discovers the allowed years from the CDS catalogue when
listing available periods, so newly published years do not require a hardcoded plugin year limit.
The CDS publishes version 2.0.7cds for 1992–2015 and version 2.1.1 from 2016 onward. Sync tracks
the declared release; new catalogue years can be ingested when requested.

---

## Copernicus — elevation (static)

| Property               | Value                                                                                                |
| ---------------------- | ---------------------------------------------------------------------------------------------------- |
| **Dataset ID**         | `copdem30_elevation_static`, `copdem90_elevation_static`                                             |
| **Variable**           | `elevation`                                                                                          |
| **Units**              | meters                                                                                               |
| **Period**             | None: no time axis                                                                                   |
| **Spatial coverage**   | Global                                                                                               |
| **Spatial resolution** | ~30 m ([GLO-30](https://earthdatahub.destine.eu/collections/copernicus-dem/datasets/GLO-30)), ~90 m ([GLO-90](https://earthdatahub.destine.eu/collections/copernicus-dem/datasets/GLO-90)) |
| **Source**             | [Copernicus / DestinE](https://earthdatahub.destine.eu/collections/copernicus-dem)                   |
| **Credentials**        | Free provider key, see [Data source credentials](credentials.md) |

Copernicus DEM Global, recording elevation height above sea level, at 30 m or 90 m. Both data
sources use the same plugin, with `product: GLO-30` or `product: GLO-90` in `ingestion.params`.
The 90 m product holds a ninth of the pixels, so it ingests faster and stores smaller for a
country-sized extent; use the 30 m product where local detail matters.

The datasets are static: they have no time axis, so each is ingested whole and shown without a time slider.

---

## Copernicus CLMS — vegetation index (NDVI V3, dekadal)

| Property               | Value                                                                                                                       |
| ---------------------- | --------------------------------------------------------------------------------------------------------------------------- |
| **Dataset ID**         | `clms_ndvi_v3_dekadal`                                                                                                      |
| **Variable**           | `ndvi`                                                                                                                      |
| **Units**              | 1 (unitless index)                                                                                                          |
| **Period**             | Dekadal: days 1–10, 11–20 and 21 to the end of the month                                                                    |
| **Spatial coverage**   | Global land, 60°S–80°N                                                                                                      |
| **Spatial resolution** | ~300 m                                                                                                                      |
| **Record start**       | 2014-01-01                                                                                                                  |
| **Source**             | [Copernicus Land Monitoring Service](https://land.copernicus.eu/en/products/vegetation/normalised-difference-vegetation-index-v3-0-300m) |
| **Credentials**        | Free provider key, see [Data source credentials](credentials.md) |

The Normalized Difference Vegetation Index from the Copernicus Land Monitoring Service (CLMS), version 3, indicates how green the vegetation is. The series comes from PROBA-V until 2018 and Sentinel-3 OLCI from 2019, both corrected for viewing angle so they form one consistent record. Each dekad draws on observations from the 30 days ending with that dekad, so consecutive dekads overlap. It is read from the [Copernicus Data Space Ecosystem](https://dataspace.copernicus.eu/).

**Completeness** — the archive up to November 2025 was processed in one go with a full year of supporting data and has very few empty pixels. Dekads produced since, in near-real time, have only the preceding 30 days of supporting data and so have more empty pixels in persistently cloudy areas and high-latitude winters. CLMS does not say whether it later reprocesses near-real-time dekads to the archive's completeness; if it does, sync will not pick that up for dekads already stored (see below).

**Sync behaviour** — each dekad is published a few days after it ends. Before each sync the API asks the Copernicus catalogue for the newest published dekad and adds the dekads missing from the store. CLMS may replace a dekad with a new production run when it fixes an issue, shown by the last number of the version (V3.0.1 becoming V3.0.2), and can release a minor version with small changes to the algorithm (V3.1). Sync does not detect either for dekads already stored: picking them up currently requires someone to notice the updated dekads and trigger a full manual re-ingestion of the dataset. Such updates seem to be rare: as of November 2026 every V3 dekad is still its first production run (V3.0.1), and the earlier V2 product only had a single run update (V2.0.1 to V2.0.2), applied to 8 of its 198 dekads.

**Transforms** — the source stores each pixel as a whole number from 0 to 250, which is scaled to NDVI with the scale and offset given in each file: NDVI = 0.004 × value − 0.08. Pixels the source flags as water, snow, missing or unknown are left empty.

**Attribution** — the [CLMS data policy](https://land.copernicus.eu/en/data-policy) requires users to acknowledge the source when publishing or sharing the data or products made from it:

> Generated using European Union's Copernicus Land Monitoring Service information; DOI: 10.2909/905223f4-2c3d-4cb6-ad8c-d6d065707465.

---

## Overture Maps — administrative divisions (feature collection)

| Property             | Value                                                                   |
| -------------------- | ----------------------------------------------------------------------- |
| **Collection ID**    | `overture_divisions`                                                    |
| **Item type**        | Feature collection (GeoParquet), not a raster                           |
| **Identity**         | `id_property: id` — Overture's own division id                          |
| **Spatial coverage** | Global; extracted for this instance's configured extent                 |
| **Version**          | The Overture release read, e.g. `2026-11-18.0`                          |
| **Licence**          | ODbL-1.0 — attribution **and** share-alike                              |
| **Source**           | [Overture Maps divisions](https://docs.overturemaps.org/guides/divisions/) |
| **Credentials**      | None |

Registered collections are served under `GET /features` and loaded inside a process graph by id
with `load_features`.

**Pick one administrative level.** A bounding-box window returns every level that overlaps it, so
the shipped template filters to a single `subtype`, coarsest first: `country`, `dependency`,
`region`, `county`, `localadmin`, `locality`, `macrohood`, `neighborhood`.

**A window crosses borders.** The bbox is a rectangle, not a country outline, so a neighbouring
country's divisions come back too. Add `country` to `filters` when that matters.

**Select divisions by name.** `name` in `filters` keeps the divisions with those names (Overture's
primary name, published as `name`), for example `filters: { subtype: county, name: [Oslo, Bergen] }`.
A name that matches no division is refused, so check its spelling against Overture's.

```yaml
- id: overture_divisions
  name: Administrative divisions (Overture Maps)
  license: ODbL-1.0
  attribution: © OpenStreetMap contributors, © Overture Maps Foundation
  source_url: https://docs.overturemaps.org/guides/divisions/
  id_property: id
  provider: overture
  params:
    theme: divisions
    filters: { subtype: county, country: SL }
```

**Refreshing** — Overture publishes monthly and the release id *is* the recorded version, so
comparing what an instance holds against the latest release answers "is this stale" without
reading the data. Each provider run reads the latest release. A feature collection is not on the
raster sync path — `POST /sync/{id}` refuses it — so refreshing means re-running the provider:
**Fetch** on its template page, or `POST /features/{id}/refresh` (add `Prefer: respond-async` to
run it as a background job). A template may name a `release`, but Overture keeps only its latest
few, about two months of them, so a named release stops working once Overture removes it and is
then refused with the releases there are.

**Other themes** — the provider is generic: `theme` selects the family (`divisions`, `buildings`,
`places`, `transportation`, `addresses`, `base`) and resolves to the type worth extracting, or
name `type` outright. Only `divisions` is shipped as a template.

**Licence obligation** — ODbL because divisions incorporate OpenStreetMap. The `license` and
`attribution` fields are the obligation, not decoration: publishing an extract without surfacing
them is a breach, and share-alike attaches to a publicly served derived database.


## DHIS2 — organisation units (feature collection)

The built-in `dhis2` provider fetches organisation units with their boundaries from a DHIS2
instance and stores them as a feature collection (GeoParquet). Each feature's id is the DHIS2 UID
(`id_property: id`), so values aggregated to these boundaries can go straight back into DHIS2 as
`orgUnit`. It needs the `dhis2` extra (`open-geo-service[dhis2]`) and a named connection. No
template is shipped, since the DHIS2 instance is yours: you declare one, as below.

**1. Configure the connection** in `geoservice.yaml`, with the token in the environment (see
[named connections](importing_to_dhis2.md#named-connections-for-server-side-plugins)):

```yaml
dhis2_connections:
  - id: national-hmis
    url: https://hmis.example.org/dhis
    token_env: DHIS2_IMPORT_TOKEN
```

**2. Declare a template** in the `vectors/` folder of your `plugins_dir`. Templates there are
read only when `plugins_dir` is set in `geoservice.yaml`, for example `plugins_dir: ./plugins`;
then add `plugins/vectors/districts.yaml`:

```yaml
- id: districts
  name: Districts (DHIS2 level 2)
  description: >-
    The districts of the national HMIS hierarchy, fetched with their boundaries from DHIS2.
    Each feature's id is the organisation unit UID, so values aggregated to a district go
    back to DHIS2 as its orgUnit.
  providers:
    - name: National HMIS (DHIS2)
      url: https://hmis.example.org/dhis
      roles: [producer, host]
  source_url: https://hmis.example.org/dhis
  id_property: id
  provider: dhis2
  params:
    connection: national-hmis
    level: 2
```

`source_url`, the page the features come from, is required of every template with a provider: it is
published as the collection's `via` link. `level` and `parent` select the organisation units as
DHIS2's own queries do: `level: 2` for every unit at level 2, `parent: <UID>` for the units under
one parent, or both. With neither, DHIS2 returns level 1. `description` and the first `providers`
entry are what the Datasets page shows under the collection's name; both are optional.

**3. Fetch it** with **Fetch** on the template's page, or `POST /features/districts/refresh` (add
`Prefer: respond-async` to run it as a background job). Fetch again when the hierarchy changes in
DHIS2.

**What it checks.** DHIS2 leaves out organisation units that have no geometry. The provider counts
them with a second request and logs how many were skipped, naming a few, so a gap is visible
rather than silent; if none of the selected units has a geometry, the fetch fails. A unit with no
UID, or the same UID twice, is refused with its name. The other DHIS2 properties (`code`, `name`,
`level`, `parent`, `parentGraph`, `groups`) are kept on each feature.

---

## Temporal resampling

Any ingested dataset can be resampled to a coarser temporal resolution (e.g. hourly → daily, daily → monthly) using the standard openEO `aggregate_temporal_period` process in a process graph. See [Processes](processes.md) for an example.
