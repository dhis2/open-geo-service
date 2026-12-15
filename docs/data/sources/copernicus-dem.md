# Copernicus DEM: elevation

Copernicus DEM Global, recording elevation height above sea level, at 30 m or 90 m. Both data
sources use the same plugin, with `product: GLO-30` or `product: GLO-90` in `ingestion.params`.
The 90 m product holds a ninth of the pixels, so it ingests faster and stores smaller for a
country-sized extent; use the 30 m product where local detail matters.

| Property               | Value                                                                                                |
| ---------------------- | ---------------------------------------------------------------------------------------------------- |
| **Dataset ID**         | `copdem30_elevation_static`, `copdem90_elevation_static`                                             |
| **Variable**           | `elevation`                                                                                          |
| **Units**              | meters                                                                                               |
| **Period**             | None: no time axis                                                                                   |
| **Spatial coverage**   | Global                                                                                               |
| **Spatial resolution** | ~30 m ([GLO-30](https://earthdatahub.destine.eu/collections/copernicus-dem/datasets/GLO-30)), ~90 m ([GLO-90](https://earthdatahub.destine.eu/collections/copernicus-dem/datasets/GLO-90)) |
| **Source**             | [Copernicus / DestinE](https://earthdatahub.destine.eu/collections/copernicus-dem)                   |
| **Credentials**        | Free provider key, see [Data source credentials](../../operate/credentials.md) |

The datasets are static: they have no time axis, so each is ingested whole and shown without a time slider.
