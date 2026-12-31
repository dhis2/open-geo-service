# NOAA GEFS: 35-day ensemble forecast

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
| **Credentials**        | None |

A 31-member ensemble forecast, issued daily. Unlike the other built-in data sources these are
**forecast cubes**: two temporal axes rather than one, so the archive keeps what each past run
predicted instead of overwriting it. See [Forecast datasets](../../plugins/rasters.md#forecast-datasets-two-temporal-axes)
for the shape and what it means for coverage and sync.

**Ensemble spread** — members are reduced to the 10th, 50th and 90th percentiles on a `quantile`
axis, rather than to a single mean. The spread is most of what an ensemble forecast is for: a
median of 2 mm with a 90th percentile of 40 mm is a different decision from one with a 90th
percentile of 3 mm.

**Transforms** — upstream steps are 3-hourly, widening to 6-hourly partway through the run, so
they are aggregated to whole forecast days; a trailing day the run does not fully cover is
dropped rather than reported short. Precipitation arrives as an average rate in `kg m-2 s-1` and
is integrated over the day to give a total in mm.

It needs no key, which makes it the easiest way to see forecast handling end to end.
