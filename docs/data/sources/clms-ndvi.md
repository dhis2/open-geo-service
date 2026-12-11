# Copernicus CLMS: vegetation index (NDVI)

The Normalized Difference Vegetation Index from the Copernicus Land Monitoring Service (CLMS), version 3, indicates how green the vegetation is. The series comes from PROBA-V until 2018 and Sentinel-3 OLCI from 2019, both corrected for viewing angle so they form one consistent record. Each dekad draws on observations from the 30 days ending with that dekad, so consecutive dekads overlap. It is read from the [Copernicus Data Space Ecosystem](https://dataspace.copernicus.eu/).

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
| **Credentials**        | Free provider key, see [Data source credentials](../../operate/credentials.md) |

**Completeness** — the archive up to November 2025 was processed in one go with a full year of supporting data and has very few empty pixels. Dekads produced since, in near-real time, have only the preceding 30 days of supporting data and so have more empty pixels in persistently cloudy areas and high-latitude winters. CLMS does not say whether it later reprocesses near-real-time dekads to the archive's completeness; if it does, sync will not pick that up for dekads already stored (see below).

**Sync behaviour** — each dekad is published a few days after it ends. Before each sync the API asks the Copernicus catalogue for the newest published dekad and adds the dekads missing from the store. CLMS may replace a dekad with a new production run when it fixes an issue, shown by the last number of the version (V3.0.1 becoming V3.0.2), and can release a minor version with small changes to the algorithm (V3.1). Sync does not detect either for dekads already stored: picking them up currently requires someone to notice the updated dekads and trigger a full manual re-ingestion of the dataset. Such updates seem to be rare: as of November 2026 every V3 dekad is still its first production run (V3.0.1), and the earlier V2 product only had a single run update (V2.0.1 to V2.0.2), applied to 8 of its 198 dekads.

**Transforms** — the source stores each pixel as a whole number from 0 to 250, which is scaled to NDVI with the scale and offset given in each file: NDVI = 0.004 × value − 0.08. Pixels the source flags as water, snow, missing or unknown are left empty.

**Attribution** — the [CLMS data policy](https://land.copernicus.eu/en/data-policy) requires users to acknowledge the source when publishing or sharing the data or products made from it:

> Generated using European Union's Copernicus Land Monitoring Service information; DOI: 10.2909/905223f4-2c3d-4cb6-ad8c-d6d065707465.
