# Built-in data sources

Every instance can fetch these data sources without adding anything. Each one describes an
upstream dataset and how it is downloaded, transformed and kept up to date. Related data
sources, such as the daily and monthly series of one product, share a page.

| Data source | What it holds | Period | Resolution | Key needed |
| --- | --- | --- | --- | --- |
| [ERA5-Land](era5.md#era5-land) | Temperature, precipitation, dewpoint, relative humidity | Daily, monthly | ~9 km | Yes |
| [ERA5-Land daily normals](era5.md#daily-normals) | Temperature and precipitation normals, 1991–2020 | Day of year | ~9 km | Yes |
| [ERA5-HEAT](era5.md#era5-heat-thermal-comfort-utci) | Thermal comfort (UTCI) | Daily | ~28 km | Yes |
| [CHIRPS v3](chirps.md) | Precipitation, final and preliminary | Daily, monthly | ~5 km | No |
| [WorldPop](worldpop.md) | Population | Yearly | ~100 m | No |
| [ESA CCI / C3S](esa-cci-land-cover.md) | Land cover class | Yearly | 300 m | Yes |
| [Copernicus DEM](copernicus-dem.md) | Elevation | None | ~30 m, ~90 m | Yes |
| [Copernicus CLMS](clms-ndvi.md) | Vegetation index (NDVI) | Dekadal | ~300 m | Yes |
| [Overture Maps](overture-maps.md) | Administrative divisions (boundaries) | None | Vector | No |
| [DHIS2](dhis2-org-units.md) | Organisation units with their geometry | None | Vector | A connection to your DHIS2 |

The keys are free; see [Data source credentials](../../operate/credentials.md). To ingest a data source for
your instance's area, use its page in the [web interface](../../operate/web-interface.md#ingesting-and-syncing-data)
or the [API](../../reference/api.md). Any raster dataset can be resampled to a coarser
period, such as daily to monthly, with a [process](../../analyse/processes.md#temporal-resampling). To add
a source that is not here, see [Extend](../../extend/index.md).
