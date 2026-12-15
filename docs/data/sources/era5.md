# ERA5-Land and ERA5-HEAT

Two global reanalysis products from ECMWF and the Copernicus Climate Change Service: ERA5-Land
for temperature, precipitation and humidity at about 9 km, and ERA5-HEAT for how hot or cold
the outdoors feels. Both need a free provider key (see [Data source credentials](../../operate/credentials.md)).

## ERA5-Land

ERA5-Land is a global reanalysis of land surface variables produced by ECMWF. It provides a consistent record from 1950 to the near-present at ~9 km resolution. The Open Geo Service ships ERA5-Land data sources covering temperature, precipitation, dewpoint and relative humidity at daily and monthly resolution, listed below.

### Credentials

ERA5-Land data comes from two providers, each with its own free key:

- **Daily datasets** read from the Copernicus Climate Data Store and need both:
    1. `CDS_API_KEY` (see [Data source credentials](../../operate/credentials.md#cds)).
    2. The licence accepted on the [ERA5-Land download page](https://cds.climate.copernicus.eu/datasets/reanalysis-era5-land?tab=download): until it is, the CDS refuses the data.
- **Monthly datasets** and the [daily normals](#daily-normals) read from Earth Data Hub and need `EDH_API_KEY` (see [Data source credentials](../../operate/credentials.md#edh)).

### Ingest your first ERA5-Land dataset

With `CDS_API_KEY` set and the licence accepted, ingest ERA5-Land daily temperature:

```bash
curl -s -X POST http://127.0.0.1:9000/ingestions \
  -H "Content-Type: application/json" \
  -d '{
    "dataset_id": "era5land_temperature_daily",
    "start": "2024-01-01",
    "end": "2024-01-31",
    "publish": true
  }' | jq
```


### Recent days are preliminary

Both sources serve the most recent days as ERA5-Land-T, computed from ECMWF's preliminary ERA5T, and replace them with final values about two months after the month in question. A month built from such days is preliminary too. Every dataset on this page therefore declares `sync.refresh_after: P4M`: a sync fetches a period again once, four months after it ends, which leaves margin over the source's usual delay. See [Preliminary periods](../../reference/architecture.md#preliminary-periods). A managed dataset lists the periods still preliminary in `provisional_periods`.

The monthly anomalies (`era5land_*_monthly_anomaly_1991_2020`) follow their monthly dataset, so a sync that replaces preliminary months recomputes them. The daily anomalies are not kept current: they are computed when run and do not follow their daily dataset, since a refresh recomputes the whole series, decades of daily data on every daily sync. Run them again to pick up new or final values.

### Temperature datasets

#### Daily (from hourly)

| Property | Value |
| --- | --- |
| **Dataset ID** | `era5land_temperature_daily` |
| **Variable** | `t2m` |
| **Units** | °C |
| **Period** | Daily |
| **Coverage** | Global, 1950–present |
| **Resolution** | ~9 km |
| **Source** | [CDS ERA5-Land analysis-ready data](https://cds.climate.copernicus.eu/datasets/reanalysis-era5-land?tab=analysis_ready_data) |
| **Credentials** | 1. Free provider key, see [Data source credentials](../../operate/credentials.md)<br>2. Accept the licence on the [dataset's download page](https://cds.climate.copernicus.eu/datasets/reanalysis-era5-land?tab=download) |
| **Lag** | ~5 days |

Daily mean temperature, averaged from the 24 hourly values of the **UTC calendar day** (00:00–23:59 UTC).

`era5land_temperature_daily_min` and `era5land_temperature_daily_max` are the same, with the daily minimum and maximum of the hourly values instead of the mean.


#### Monthly

| Property | Value |
| --- | --- |
| **Dataset ID** | `era5land_temperature_monthly` |
| **Variable** | `t2m` |
| **Units** | °C |
| **Period** | Monthly |
| **Coverage** | Global, 1950–present |
| **Resolution** | ~9 km |
| **Source** | [Earth Data Hub ERA5-Land daily](https://earthdatahub.destine.eu/collections/era5/datasets/era5-land-daily) |
| **Credentials** | Free provider key, see [Data source credentials](../../operate/credentials.md) |
| **Lag** | Available after each month is complete in the source |

Monthly mean 2 m temperature, averaged from the Earth Data Hub daily means of the calendar month. Only complete months are ingested.


### Precipitation datasets

Precipitation values represent **total precipitation reaching the surface**, including rain and snow as liquid-equivalent water. Units are **mm**, a total: the daily value is the day's total, and the monthly value the month's. xclim's drought indices take a rate instead: see [Precipitation totals and rates](../../analyse/climate-indices.md#precipitation-totals-and-rates).

#### Daily (from hourly)

| Property | Value |
| --- | --- |
| **Dataset ID** | `era5land_precipitation_daily` |
| **Variable** | `tp` |
| **Units** | mm |
| **Period** | Daily |
| **Coverage** | Global, 1950–present |
| **Resolution** | ~9 km |
| **Source** | [CDS ERA5-Land analysis-ready data](https://cds.climate.copernicus.eu/datasets/reanalysis-era5-land?tab=analysis_ready_data) |
| **Credentials** | 1. Free provider key, see [Data source credentials](../../operate/credentials.md)<br>2. Accept the licence on the [dataset's download page](https://cds.climate.copernicus.eu/datasets/reanalysis-era5-land?tab=download) |
| **Lag** | ~6 days |

Total precipitation for the **UTC calendar day**, summed from the 24 hourly values of that day.

Each hourly precipitation value is the total for the hour *ending* at its timestamp, so the value stamped 00:00 belongs to the previous day. A day therefore sums the values stamped 01:00 through 00:00 the next day. The CDS publishes whole days of timestamps (00:00–23:00), so the hour that closes the latest day only arrives with the next day's update: precipitation always ends one day earlier than temperature, and that day is appended on the next sync.


#### Monthly

| Property | Value |
| --- | --- |
| **Dataset ID** | `era5land_precipitation_monthly` |
| **Variable** | `tp` |
| **Units** | mm |
| **Period** | Monthly |
| **Coverage** | Global, 1950–present |
| **Resolution** | ~9 km |
| **Source** | [Earth Data Hub ERA5-Land daily](https://earthdatahub.destine.eu/collections/era5/datasets/era5-land-daily) |
| **Credentials** | Free provider key, see [Data source credentials](../../operate/credentials.md) |
| **Lag** | Available after each month is complete in the source |

Total precipitation for the calendar month, summed from the Earth Data Hub daily totals. Only complete months are ingested.


### Humidity datasets

#### Daily dewpoint (from hourly)

| Property | Value |
| --- | --- |
| **Dataset ID** | `era5land_dewpoint_daily` |
| **Variable** | `d2m` |
| **Units** | °C |
| **Period** | Daily |
| **Coverage** | Global, 1950–present |
| **Resolution** | ~9 km |
| **Source** | [CDS ERA5-Land analysis-ready data](https://cds.climate.copernicus.eu/datasets/reanalysis-era5-land?tab=analysis_ready_data) |
| **Credentials** | 1. Free provider key, see [Data source credentials](../../operate/credentials.md)<br>2. Accept the licence on the [dataset's download page](https://cds.climate.copernicus.eu/datasets/reanalysis-era5-land?tab=download) |
| **Lag** | ~5 days |

Daily mean 2 m dewpoint temperature, averaged from the 24 hourly values of the **UTC calendar day**. Dewpoint is the temperature at which water vapor will start condensing as dew.

Together with `era5land_temperature_daily`, it can be used as input to the [`relative_humidity_from_daily_dewpoint`](../../analyse/workflows.md#relative-humidity-from-daily-dewpoint) workflow, which publishes an estimated daily relative humidity where only daily inputs exist.


#### Daily relative humidity (from hourly)

| Property | Value |
| --- | --- |
| **Dataset ID** | `era5land_relative_humidity_daily` |
| **Variable** | `rh` |
| **Units** | % |
| **Period** | Daily |
| **Coverage** | Global, 1950–present |
| **Resolution** | ~9 km |
| **Source** | [CDS ERA5-Land analysis-ready data](https://cds.climate.copernicus.eu/datasets/reanalysis-era5-land?tab=analysis_ready_data) |
| **Credentials** | 1. Free provider key, see [Data source credentials](../../operate/credentials.md)<br>2. Accept the licence on the [dataset's download page](https://cds.climate.copernicus.eu/datasets/reanalysis-era5-land?tab=download) |
| **Lag** | ~5 days |

Daily mean 2 m relative humidity for the **UTC calendar day**. It is computed for each hour from the hourly temperature and dewpoint, then averaged. Computing it from daily means instead underestimates it, most where days are hot and nights cool, because saturation vapour pressure rises exponentially with temperature. Ingesting it reads both hourly variables.

`era5land_relative_humidity_daily_min` and `era5land_relative_humidity_daily_max` are the same, with the daily minimum and maximum of the hourly values instead of the mean. The `relative_humidity_from_daily_dewpoint` workflow cannot produce these, as it estimates relative humidity from daily means only.


### Daily normals

| Property | Value |
| --- | --- |
| **Dataset IDs** | `era5land_temperature_daily_normal_1991_2020`, `era5land_precipitation_daily_normal_1991_2020` |
| **Variables** | `t2m` (°C), `tp` (mm) |
| **Period** | Day of year (366 values), reference period 1991–2020 |
| **Coverage** | Global |
| **Resolution** | ~9 km |
| **Source** | [Earth Data Hub ERA5-Land daily](https://earthdatahub.destine.eu/collections/era5/datasets/era5-land-daily) |
| **Credentials** | Free provider key, see [Data source credentials](../../operate/credentials.md#edh) |

The average daily mean temperature, and the average daily precipitation total, for each day of the
year over 1991–2020, smoothed over a 31-day window. They are computed from the Earth Data Hub daily
values for the instance's extent when ingested, and are the baseline the daily
[climate anomalies](../../analyse/workflows.md#climate-anomalies) are measured against. A normal does not
change, so it is not synced.


### Choosing the right dataset

| Use case | Recommended dataset |
| --- | --- |
| Daily health modelling | `era5land_temperature_daily` / `era5land_precipitation_daily` |
| Monthly climate–health modelling | `era5land_temperature_monthly` / `era5land_precipitation_monthly` |
| Comparing a day with what is usual for it | `era5land_temperature_daily_normal_1991_2020` / `era5land_precipitation_daily_normal_1991_2020` |

## ERA5-HEAT: thermal comfort (UTCI)

The Universal Thermal Climate Index: how hot or cold the outdoors feels to the body, from air temperature, humidity, wind and radiation. The daily mean is averaged from the hourly values of the UTC calendar day. `era5heat_utci_daily_max` and `era5heat_utci_daily_min` are the same, with the daily maximum and minimum.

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
| **Credentials**        | 1. Free provider key, see [Data source credentials](../../operate/credentials.md)<br>2. Accept the licence on the [dataset's download page](https://cds.climate.copernicus.eu/datasets/derived-utci-historical?tab=download) |

**Sync behaviour** — new days are appended as the source publishes them, about five days behind. Recent days are the intermediate product, computed from ECMWF's preliminary ERA5T, and are replaced by the consolidated product from final ERA5 later. Each template declares `sync.refresh_after: P4M`, so a sync fetches a day again once, four months after it, when its final values are out. See [Preliminary periods](../../reference/architecture.md#preliminary-periods).
