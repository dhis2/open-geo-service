# Built-in data sources

Every instance can fetch these data sources without adding anything. Each one describes an
upstream dataset and how it is downloaded, transformed and kept up to date. Related data
sources, such as the daily and monthly series of one product, share a page. Several of them
need free registration and a key, named in the Key column; see
[Data source credentials](../../setup/credentials.md).

| Data source | What it holds | Period | Resolution | Key |
| --- | --- | --- | --- | --- |
| [ERA5-Land](era5.md#era5-land) | Temperature, precipitation, dewpoint, relative humidity | Daily, monthly | ~9 km | [CDS](../../setup/credentials.md#cds) for daily, [EDH](../../setup/credentials.md#edh) for monthly |
| [ERA5-HEAT](era5.md#era5-heat-thermal-comfort-utci) | Thermal comfort (UTCI) | Daily | ~28 km | [CDS](../../setup/credentials.md#cds) |
| [CHIRPS v3](chirps.md) | Precipitation, final and preliminary | Daily, monthly | ~5 km | None |
| [WorldPop](worldpop.md) | Population | Yearly | ~100 m | None |
| [ESA CCI / C3S](esa-cci-land-cover.md) | Land cover class | Yearly | 300 m | [CDS](../../setup/credentials.md#cds) |
| [Copernicus DEM](copernicus-dem.md) | Elevation | None | ~30 m, ~90 m | [EDH](../../setup/credentials.md#edh) |
| [Copernicus CLMS](clms-ndvi.md) | Vegetation index (NDVI) | Dekadal | ~300 m | [CDSE](../../setup/credentials.md#cdse) |
| [NOAA GEFS](gefs.md) | Temperature and precipitation forecast, 31-member ensemble | Daily, 35 days ahead | ~28 km | None |
| [C3S seasonal forecast](c3s-seasonal.md) | Temperature and precipitation anomaly forecast | Monthly, 6 months ahead | ~110 km | [CDS](../../setup/credentials.md#cds) |
| [Overture Maps](overture-maps.md) | Administrative divisions (boundaries) | None | Vector | None |
| [DHIS2](dhis2-org-units.md) | Organisation units with their geometry | None | Vector | A connection to your DHIS2 |

To ingest a data source for
your instance's area, use its page in the [web interface](../../interfaces/web-interface.md#ingesting-and-syncing-data)
or the [API](../../reference/api.md). Any raster dataset can be resampled to a coarser
period, such as daily to monthly, with a [process](../../analysis/processes.md#temporal-resampling). To add
a source that is not here, see [Plugins](../../plugins/index.md).
