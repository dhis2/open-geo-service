# Processes

A process is one step of analysis: sum daily rainfall by month, compute a heat index from
temperature and humidity, average a raster over each district. Chained together in a process
graph, processes are how everything on Open Geo Service is analysed: from the openEO Web
Editor, an openEO client in Python, R or JavaScript, a [workflow](workflows.md), a
[derived dataset](../datasets/derived-datasets.md) or a pipeline that delivers results to another system. Every process
below is listed at `GET /processes` and called by its id.

## What ships

**Standard openEO processes.** More than 120, from loading and filtering data to arithmetic,
reductions, and aggregation over time and space (`aggregate_temporal_period`,
`aggregate_spatial`, `reduce_dimension`). They are what every openEO client and tutorial
already speaks, so use one when it covers the step. See [openEO](openeo.md#available-processes).

**Climate indices.** The peer-reviewed indicators of xclim, such as SPI, SPEI, heat-wave and
growing-season indices, each a process. See [Climate indices](climate-indices.md).

**Meteorological calculations.** The thermodynamic functions of earthkit-meteo, such as
relative humidity, dewpoint and wet-bulb temperature, with their units checked. See
[Meteorological calculations](#meteorological-calculations-earthkit-meteo) below.

**Open Geo Service processes.** Steps openEO does not name, for working with health and
administrative data:

| Process | What it does |
|---|---|
| `aggregate_spatial_weighted` | Statistics of a raster within each feature, each cell weighted by the share of it the feature covers, with the coverage of each value; a point takes the value of its cell |
| `aggregate_spatial_classes` | Per class of a categorical raster, such as land cover, within each feature: the share of its area, the majority class, or a total such as population per class |
| `aggregate_dekads` | Dekadal data to months or ISO weeks, weighted by day overlap |
| `climatological_normal` | The multi-year average for each day or month of the year |
| `compute_anomaly` | Observations minus a climatological normal |
| `amount2rate`, `rate2amount` | Precipitation totals to rates and back (see [Precipitation totals and rates](climate-indices.md#precipitation-totals-and-rates)) |
| `convert_units` | Values in other units, such as kelvin to `degC`, so a result matches the units of the dataset it is saved to (see [Units of an index](climate-indices.md#units-of-an-index)) |
| `load_features` | A registered feature collection, such as districts, to aggregate over |
| `load_table` | A table dataset's values per feature and period |

When the process you need is not here, add it: see [Process plugins](../plugins/processes.md).

## Meteorological calculations (earthkit-meteo)

The thermodynamic and wind functions of ECMWF's [earthkit-meteo](https://earthkit.ecmwf.int)
are processes too: quantities computed from other quantities, useful as inputs to an index or a
health model. Every thermodynamic function with a single cube output is registered; of the wind
functions, only speed and direction are, since the others take latitudes or model levels rather
than surface cubes:

#### Humidity and vapour pressure

| Process | Computes |
|---|---|
| `dewpoint_from_relative_humidity` | Dewpoint temperature from relative humidity |
| `dewpoint_from_specific_humidity` | Dewpoint temperature from specific humidity |
| `mixing_ratio_from_dewpoint` | Mixing ratio from dewpoint |
| `mixing_ratio_from_specific_humidity` | Mixing ratio from specific humidity |
| `mixing_ratio_from_vapour_pressure` | Mixing ratio from vapour pressure |
| `relative_humidity_from_dewpoint` | Relative humidity from dewpoint temperature |
| `relative_humidity_from_specific_humidity` | Relative humidity from specific humidity |
| `saturation_mixing_ratio` | Saturation mixing ratio from temperature with respect to a phase |
| `saturation_mixing_ratio_slope` | Slope of saturation mixing ratio with respect to temperature |
| `saturation_specific_humidity` | Saturation specific humidity from temperature with respect to a phase |
| `saturation_specific_humidity_slope` | Slope of saturation specific humidity with respect to temperature |
| `saturation_vapour_pressure` | Saturation vapour pressure from temperature with respect to a phase |
| `saturation_vapour_pressure_slope` | Slope of saturation vapour pressure with respect to temperature |
| `specific_humidity_from_dewpoint` | Specific humidity from dewpoint |
| `specific_humidity_from_mixing_ratio` | Specific humidity from mixing ratio |
| `specific_humidity_from_relative_humidity` | Specific humidity from relative humidity |
| `specific_humidity_from_vapour_pressure` | Specific humidity from vapour pressure |
| `vapour_pressure_from_mixing_ratio` | Vapour pressure from mixing ratio |
| `vapour_pressure_from_specific_humidity` | Vapour pressure from specific humidity |

#### Heat stress

| Process | Computes |
|---|---|
| `wet_bulb_potential_temperature_from_dewpoint` | Pseudo-adiabatic wet bulb potential temperature from dewpoint |
| `wet_bulb_potential_temperature_from_specific_humidity` | Pseudo-adiabatic wet bulb potential temperature from specific humidity |
| `wet_bulb_temperature_from_dewpoint` | Pseudo-adiabatic wet bulb temperature from dewpoint |
| `wet_bulb_temperature_from_specific_humidity` | Pseudo-adiabatic wet bulb temperature from specific humidity |

#### Air temperature and stability

| Process | Computes |
|---|---|
| `ept_from_dewpoint` | Equivalent potential temperature from dewpoint |
| `ept_from_specific_humidity` | Equivalent potential temperature from specific humidity |
| `lcl_temperature` | Lifting condensation level temperature from dewpoint |
| `potential_temperature` | Potential temperature |
| `pressure_on_dry_adiabat` | Pressure on a dry adiabat |
| `saturation_ept` | Saturation equivalent potential temperature |
| `specific_gas_constant` | Specific gas constant of moist air |
| `temperature_from_potential_temperature` | Temperature from potential temperature |
| `temperature_from_saturation_vapour_pressure` | Temperature from saturation vapour pressure |
| `temperature_on_dry_adiabat` | Temperature on a dry adiabat |
| `temperature_on_moist_adiabat` | Temperature on a moist adiabat (pseudoadiabat) |
| `virtual_potential_temperature` | Virtual potential temperature from temperature and specific humidity |
| `virtual_temperature` | Virtual temperature from temperature and specific humidity |

#### Wind

| Process | Computes |
|---|---|
| `wind_speed` | Wind speed (m/s) from the eastward (`u`) and northward (`v`) components |
| `wind_direction` | The direction the wind blows from, in degrees clockwise from north; no value where the air is calm (both components zero) |

Relative humidity from temperature and dewpoint is the common case:

```python
t2m = conn.load_collection("era5land_temperature_daily")
d2m = conn.load_collection("era5land_dewpoint_daily")

rh = t2m.process("relative_humidity_from_dewpoint", arguments={"t": t2m, "td": d2m})
```

Both cubes are passed explicitly: the collection you call `.process()` on is only the entry
point, not an implicit first argument. Where you only need relative humidity, read
`era5land_relative_humidity_daily` instead: it is computed from hourly values, which is more
accurate than an estimate from daily means (see
[Relative humidity from daily dewpoint](workflows.md#relative-humidity-from-daily-dewpoint)).

`GET /processes` lists them with their parameters, for the earthkit-meteo version installed.

### Units are converted for you

These functions expect ECMWF's native units — temperature in **K**, pressure in **Pa** — and do no checking of their own. Our stores are usually not in those units: ERA5-Land temperature is converted to `degC` at ingest. Passing `degC` where `K` is expected produces no error, just a wrong number.

The registered processes therefore enforce units on the way in. A cube in a compatible unit is converted (`degC` → `K`, `hPa` → `Pa`, `km/h` or knots → `m/s`); a cube whose `units` attribute is missing or incompatible is rejected with an explanatory error.

So the call above needs no change on a `degC` store: `era5land_temperature_daily` and `era5land_dewpoint_daily` are both converted to `K` on the way in, and the answer is correct without a manual conversion step.

If a cube is rejected for missing units, the fix is to declare `units` on the variable in its dataset template — that value is what gets CF-stamped at ingest.

## Use a process

Processes run in a process graph, synchronously or as a batch job; see [openEO](openeo.md) for
connecting a client and running one, and for
[what never to put in a process argument](openeo.md#what-a-process-graph-publishes). The
example below is the most common first step.

## Temporal resampling

Temporal resampling, such as daily to monthly, is done with the standard openEO
`aggregate_temporal_period` process. This graph turns daily precipitation into monthly totals:

```json
{
  "process_graph": {
    "load": {
      "process_id": "load_collection",
      "arguments": { "id": "era5land_precipitation_daily" }
    },
    "monthly": {
      "process_id": "aggregate_temporal_period",
      "arguments": {
        "data": { "from_node": "load" },
        "period": "month",
        "reducer": {
          "process_graph": {
            "total": {
              "process_id": "sum",
              "arguments": {
                "data": { "from_parameter": "data" }
              },
              "result": true
            }
          }
        }
      },
      "result": true
    }
  }
}
```

Use `mean` for temperature and `sum` for precipitation: every precipitation dataset holds each
period's total in mm, so the sum of the days is the month's total in mm. A cell with no data in
any step of a period, such as one over the sea, is no-data, not 0, as the openEO `sum` process
specifies; a cell missing only some steps gets the sum of the steps it has. Where a monthly dataset exists, such
as `era5land_precipitation_monthly`, read it instead: it is far smaller than the daily one.

See the [openEO guide](openeo.md) and the [openEO process specification](https://processes.openeo.org/#aggregate_temporal_period) for the full parameter reference.
