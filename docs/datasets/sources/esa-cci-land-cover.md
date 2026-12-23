# ESA CCI / C3S: land cover

Each yearly raster contains the ESA CCI / C3S land-cover map in its 37 Land Cover Classification
System (LCCS) classes. This is a categorical dataset which uses categorical **mode**
resampling when building overviews rather than averaging the class codes. The no-data code (0) is
stored as missing data.

Its share of each class per org unit or other feature comes from the
[`aggregate_classes_by_features`](../../analysis/workflows.md#built-in-workflows) workflow, as a
pipeline or a saved table; a facility point takes the class of the cell it falls in.

| Property               | Value                                                                 |
| ---------------------- | --------------------------------------------------------------------- |
| **Dataset ID**         | `esacci_landcover_class_yearly`                                       |
| **Variable**           | `lccs_class`                                                          |
| **Units**              | dimensionless class codes                                             |
| **Period**             | Yearly                                                                |
| **Spatial coverage**   | Global                                                                |
| **Spatial resolution** | 300 m                                                                 |
| **Record start**       | 1992                                                                  |
| **Record end**         | The latest year in the CDS catalogue, discovered when periods are listed |
| **Source**             | [ESA CCI / C3S land cover](https://cds.climate.copernicus.eu/datasets/satellite-land-cover) |
| **Credentials**        | 1. Free provider key, see [Data source credentials](../../setup/credentials.md)<br>2. Accept the licence on the [dataset's download page](https://cds.climate.copernicus.eu/datasets/satellite-land-cover?tab=download) |

**Availability and sync** — the plugin discovers the allowed years from the CDS catalogue when
listing available periods, so newly published years do not require a hardcoded plugin year limit.
The CDS publishes version 2.0.7cds for 1992–2015 and version 2.1.1 from 2016 onward. Sync tracks
the declared release; new catalogue years can be ingested when requested.
