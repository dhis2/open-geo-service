# CHIRPS v3

CHIRPS (Climate Hazards Group InfraRed Precipitation with Station data) v3 is quasi-global
rainfall from 1981, at about 5 km, from the Climate Hazards Center. Open Geo Service offers it
as final daily and monthly totals, and as a preliminary daily series for the current month. None
needs a key.

## Where the data is read from

All three CHIRPS3 datasets are read from [dynamical.org](https://dynamical.org/catalog/ucsb-chc-chirps-analysis-final/), which republishes the Climate Hazards Center's final and preliminary daily products as Icechunk Zarr stores on AWS Open Data. It updates daily and adds no delay to CHC's own releases. The values are CHC's, rounded in their least significant bits for compression: they differ from CHC's GeoTIFFs by well under 0.1 mm.

## Daily precipitation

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

## Preliminary daily precipitation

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

## Monthly precipitation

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

**Transforms** — each month is the sum of its daily totals in mm, which equals CHC's own monthly total. Every precipitation dataset, normal and absolute anomaly is a total in mm, so they combine directly. xclim's drought indices take a rate instead: see [Precipitation totals and rates](../../analysis/climate-indices.md#precipitation-totals-and-rates).
