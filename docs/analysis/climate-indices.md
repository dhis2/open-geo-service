# Climate indices

The Open Geo Service exposes the [xclim](https://xclim.readthedocs.io) climate indicators, about 180 peer-reviewed, CF-compliant indices, as native openEO processes. Each appears automatically in `GET /processes` and is callable by name from any openEO process graph or client, with no additional configuration.

Indicators that return more than one output (such as `cffwis` and `rain_season`) are left out, since a process returns one datacube. So are xclim's generic indicators, the anuclim, cf and icclim collections, which repeat the core indicators under other names, and most of its `convert` realm, whose humidity and vapour-pressure converters repeat the [earthkit-meteo processes](processes.md#meteorological-calculations-earthkit-meteo).

---

## What is available

The indicators come from three xclim realms, plus the water-budget converters SPEI needs:

| Module | Domain | Examples |
|---|---|---|
| `atmos` | Atmospheric | SPI, SPEI, dry and wet spells, TX days above, heat wave frequency, frost days, growing degree days, … |
| `land` | Land surface | Snow water equivalent, soil freeze/thaw, … |
| `seaIce` | Sea ice | Ice extent, concentration trends |
| `convert` | Conversions | `potential_evapotranspiration`, `water_budget`, `water_budget_from_tas` |

Browse the full list from any connected client:

```python
import openeo

conn = openeo.connect("http://your-instance:9000")
processes = conn.list_processes()
print([p.id for p in processes])
```

Or call `GET /processes` directly and search by keyword. In the openEO editor at `/openeo/`, the search box filters by id and summary.

### Units of an index

An indicator returns its own units: `tg_mean` gives a mean temperature in kelvin, whatever the input's units. A result saved to a dataset must carry the units the dataset declares, and one in kelvin is refused by a dataset in `degC` rather than relabelled. Convert it in the process graph with `convert_units`, between the indicator and `save_result`:

```python
monthly = temperature.process("tg_mean", arguments={"tas": temperature, "freq": "MS"})  # K
celsius = monthly.process("convert_units", arguments={"data": monthly, "units": "degC"})
```

A temperature difference, such as an absolute anomaly from `compute_anomaly` or a diurnal temperature range, converts without the offset: an anomaly of -0.2 K is -0.2 degC. An anomaly built by hand with `subtract` keeps the input's units without marking it a difference, so `convert_units` to `degC` applies the offset and 2 K becomes -271.15 degC. Use `compute_anomaly`, which marks a temperature anomaly as a difference.

Units of another quantity, such as kelvin to `mm`, are refused, and so is data that does not say its units.

---

## Precipitation totals and rates

Open Geo Service stores precipitation as **totals**: `mm` per day for daily datasets and `mm` per month for monthly ones. Two things need a **rate** instead:

- **xclim's precipitation indicators** ([SPI](#standardized-precipitation-index-spi), SPEI's `water_budget`, dry and wet spells and the rest), which refuse a total with *"Data units mm are not compatible with requested [precipitation]"*.
- **Comparisons across periods of different length.** January's total covers 31 days and February's 28 or 29, so a February total looks drier than the same daily rainfall in January. As a rate in mm/d, months compare directly with each other and with daily data.

Convert in the process graph with `amount2rate`, between `load_collection` and whatever needs the rate. In the openEO Python client:

```python
precip = conn.load_collection("chirps3_precipitation_monthly", temporal_extent=["2020-01-01", "2023-12-31"])
rate = precip.process("amount2rate", arguments={"data": precip})  # mm/d
```

As a process graph:

```json
{
  "process_graph": {
    "load": {
      "process_id": "load_collection",
      "arguments": {
        "id": "chirps3_precipitation_monthly",
        "temporal_extent": ["2020-01-01", "2023-12-31"]
      }
    },
    "rate": {
      "process_id": "amount2rate",
      "arguments": { "data": { "from_node": "load" } },
      "result": true
    }
  }
}
```

`amount2rate` divides each step by its own length, so a 29-day February is handled correctly, and `out_units` selects another unit (`mm/d` by default). `rate2amount` goes the other way, from a rate to the total over each step (`mm` by default), for example to turn a computed rate back into monthly totals. For daily data the numbers do not change: a day's total in mm is its rate in mm/d.

### Why totals

Totals are what users expect, what reporting products and the Climate App use, and how [WMO-No. 1203](https://library.wmo.int/records/item/55797-wmo-guidelines-on-the-calculation-of-climate-normals) treats precipitation: a sum parameter, where the monthly value is the month's total and the monthly normal is the mean of the monthly totals. One stored copy serves both needs, since rates come from `amount2rate`.

### Limitations

- **At least 3 regular time steps.** The length of a step is inferred from the time axis, which needs at least 3 steps with none missing. A shorter or gappy cube is refused; widen `temporal_extent`.
- **Climatologies are not converted.** A normal has a `dayofyear` or `month` axis rather than dates, so it is refused. A rate normal is about the monthly normal total divided by the days in the month, with February counted as 28.25 days as in WMO-No. 1203.
- **SPI over several months** (`window` > 1) averages the monthly rates rather than summing the totals, so each month counts equally whatever its length. See [SPI](#standardized-precipitation-index-spi).

---

## Standardized Precipitation Index (SPI)

SPI is the primary drought monitoring index. The `spi` process is xclim's [`standardized_precipitation_index`](https://xclim.readthedocs.io/en/stable/indicators.html) as xclim ships it. It takes a precipitation rate, so convert the stored totals with [`amount2rate`](#precipitation-totals-and-rates) first: `load_collection -> amount2rate -> spi`. Daily or monthly data both work; `freq="MS"` gives monthly SPI.

The `window` parameter selects the accumulation timescale:

| Process call | Timescale |
|---|---|
| `spi(pr, window=1)` | SPI-1 — short-term moisture anomaly |
| `spi(pr, window=3)` | SPI-3 — seasonal drought |
| `spi(pr, window=6)` | SPI-6 — medium-term drought |
| `spi(pr, window=12)` | SPI-12 — long-term / groundwater recharge |

xclim averages the monthly rates over the window rather than summing monthly totals, so each month counts equally whatever its length. SPI-3 is therefore close to, but not exactly, SPI of 3-month totals as [WMO-No. 1090](https://uncclearn.org/resources/library/standardized-precipitation-index-user-guide) defines it.

### Python client

```python
import openeo

conn = openeo.connect("http://your-instance:9000")

precip = conn.load_collection(
    "chirps3_precipitation_daily",
    temporal_extent=["2000-01-01", "2023-12-31"],
)

rate = precip.process("amount2rate", arguments={"data": precip})
spi3 = rate.process(
    "spi",
    arguments={
        "pr": rate,
        "window": 3,
        "freq": "MS",
        "cal_start": "2000-01-01",
        "cal_end": "2020-12-31",
        "dist": "gamma",
        "fitkwargs": {"floc": 0},
    },
)

job = spi3.save_result("Zarr").create_job()
job.start_and_wait()
```

### Process graph (JSON)

```json
{
  "process_graph": {
    "load": {
      "process_id": "load_collection",
      "arguments": {
        "id": "chirps3_precipitation_daily",
        "temporal_extent": ["2000-01-01", "2023-12-31"]
      }
    },
    "rate": {
      "process_id": "amount2rate",
      "arguments": { "data": { "from_node": "load" } }
    },
    "spi": {
      "process_id": "spi",
      "arguments": {
        "pr": { "from_node": "rate" },
        "window": 3,
        "freq": "MS",
        "cal_start": "2000-01-01",
        "cal_end": "2020-12-31",
        "dist": "gamma",
        "fitkwargs": { "floc": 0 }
      },
      "result": true
    }
  }
}
```

### Parameters

| Parameter | Type | Default | Description |
|---|---|---|---|
| `pr` | datacube | — | Precipitation rate, such as the mm/d output of `amount2rate` |
| `window` | integer | `1` | Accumulation window in months (1=SPI-1, 3=SPI-3, 6=SPI-6) |
| `cal_start` | string | start of record | Calibration period start (YYYY-MM-DD) |
| `cal_end` | string | end of record | Calibration period end (YYYY-MM-DD) |
| `freq` | string | `"MS"` | Output frequency — `"MS"` = monthly, `None` = pre-aggregated input |
| `dist`, `method`, `fitkwargs` | | xclim's | The fitted distribution and how it is fitted |

SPI values are standardised: `0` = climatological median, `±1` = moderate anomaly, `±2` = extreme anomaly.

By default xclim fits a two-parameter gamma distribution (`loc` fixed at 0) by maximum likelihood, and gives windows without rain their own probability rather than fitting them. Pass `dist`, `method` and `fitkwargs` to fit otherwise, for example `method: "APP"` with `fitkwargs: {"floc": 0}` for L-moments; `GET /processes` lists the options. The examples above pass that default explicitly, `dist: "gamma"` with `fitkwargs: {"floc": 0}`: left out, the fit is the same, but xclim logs a warning that its default changed in xclim 1.0.1.

The result carries the fit's counts of dry and valid values per month, `number_of_zeros` and `number_of_notnull`, as extra coordinates. They are stored with a published result, which makes its store larger, and stop a result too large for a flat store (over 1024×1024 cells) from being published.

---

## Standardized Precipitation Evapotranspiration Index (SPEI)

SPEI is SPI applied to the water budget, precipitation minus potential evapotranspiration, so it also captures drought driven by heat. Build the budget from a precipitation rate and an evapotranspiration estimate, here Hargreaves (1985) from daily minimum and maximum temperature:

```python
extent = ["2000-01-01", "2023-12-31"]
precip = conn.load_collection("era5land_precipitation_daily", temporal_extent=extent)
tasmin = conn.load_collection("era5land_temperature_daily_min", temporal_extent=extent)
tasmax = conn.load_collection("era5land_temperature_daily_max", temporal_extent=extent)

rate = precip.process("amount2rate", arguments={"data": precip})
pet = tasmin.process(
    "potential_evapotranspiration",
    arguments={"tasmin": tasmin, "tasmax": tasmax, "method": "hargreaves85"},
)
wb = rate.process("water_budget", arguments={"pr": rate, "evspsblpot": pet})
spei3 = wb.process("spei", arguments={"wb": wb, "freq": "MS", "window": 3})
```

As a process graph:

```json
{
  "process_graph": {
    "precip": {
      "process_id": "load_collection",
      "arguments": { "id": "era5land_precipitation_daily", "temporal_extent": ["2000-01-01", "2023-12-31"] }
    },
    "tasmin": {
      "process_id": "load_collection",
      "arguments": { "id": "era5land_temperature_daily_min", "temporal_extent": ["2000-01-01", "2023-12-31"] }
    },
    "tasmax": {
      "process_id": "load_collection",
      "arguments": { "id": "era5land_temperature_daily_max", "temporal_extent": ["2000-01-01", "2023-12-31"] }
    },
    "rate": {
      "process_id": "amount2rate",
      "arguments": { "data": { "from_node": "precip" } }
    },
    "pet": {
      "process_id": "potential_evapotranspiration",
      "arguments": {
        "tasmin": { "from_node": "tasmin" },
        "tasmax": { "from_node": "tasmax" },
        "method": "hargreaves85"
      }
    },
    "wb": {
      "process_id": "water_budget",
      "arguments": { "pr": { "from_node": "rate" }, "evspsblpot": { "from_node": "pet" } }
    },
    "spei": {
      "process_id": "spei",
      "arguments": { "wb": { "from_node": "wb" }, "freq": "MS", "window": 3 },
      "result": true
    }
  }
}
```

The cubes must share a grid, which the three ERA5-Land datasets do; to combine sources such as CHIRPS3 precipitation with ERA5-Land temperature, resample one onto the other first (`resample_cube_spatial`). The evapotranspiration methods need the latitude of each cell, which is read from the cube's `y` coordinate when its CRS is geographic, as it is for every built-in dataset.

`water_budget_from_tas` computes the budget in one step from precipitation and temperature, choosing the evapotranspiration method with its `method` argument.

---

## Other common indices

### Consecutive dry / wet days

These take a precipitation rate too:

```python
rate = precip.process("amount2rate", arguments={"data": precip})

# Annual maximum consecutive dry days (CDD)
rate.process("dry_spell_max_length", arguments={"pr": rate, "thresh": "1 mm", "window": 1, "freq": "YS"})

# Monthly maximum consecutive wet days (CWD)
rate.process("wet_spell_max_length", arguments={"pr": rate, "thresh": "1 mm", "window": 1, "freq": "MS"})
```

### Days above temperature threshold

```python
# TX days above 35°C per year
tmax.process("tx_days_above", arguments={"tasmax": tmax, "thresh": "35 degC", "freq": "YS"})
```

### Heat wave frequency

```python
# Annual count of heat waves (≥3 consecutive days with Tmax>35°C and Tmin>20°C)
tmax.process(
    "heat_wave_frequency",
    arguments={
        "tasmin": tmin,
        "tasmax": tmax,
        "thresh_tasmin": "20 degC",
        "thresh_tasmax": "35 degC",
        "freq": "YS",
    },
)
```

### Indicators replaced in xclim 1.0

xclim 1.0 deprecated five indicators in favour of more general spell indicators, and Open Geo Service lists only the replacements. Process graphs that use an old id need its replacement, with the arguments below: the replacements' own defaults differ, so the id alone changes the result (`hot_spell_total_length` counts spells of 3 days above 30 °C, where `heat_wave_index` counted 5 days above 25 °C).

| Old id | Replacement | Arguments that keep the old values |
|---|---|---|
| `cdd` | `dry_spell_max_length` | `thresh: "1 mm"`, `window: 1` |
| `cwd` | `wet_spell_max_length` | `thresh: "1 mm"`, `window: 1` |
| `heat_wave_index` | `hot_spell_total_length` | `thresh: "25 degC"`, `window: 5` |
| `cold_spell_days` | `cold_spell_total_length` | the same `thresh`, `window: 5` |
| `maximum_consecutive_warm_days` | `hot_spell_max_length` | `thresh: "25 degC"` |

`cdd` and `cwd` took the threshold as a rate (`1 mm/day`); their replacements take a daily amount and have no `condition` or `min_gap`. The `op` of `heat_wave_index` and `maximum_consecutive_warm_days` is `condition` in their replacements. Other arguments carry over. An xclim upgrade that deprecates another indicator is held back until the indicator is reviewed and added to this table.

---

## Meteorological calculations

Humidity, dewpoint, wet-bulb temperature and other thermodynamic quantities are not indices but
inputs to one. They are processes too; see
[Meteorological calculations](processes.md#meteorological-calculations-earthkit-meteo).

---

## Customising an index

To change an index's defaults or replace it on one instance, see
[Process plugins](../plugins/processes.md).

---

## References

- [xclim documentation](https://xclim.readthedocs.io)
- [xclim indicator catalogue](https://xclim.readthedocs.io/en/stable/indicators.html)
- [earthkit-meteo documentation](https://earthkit-meteo.readthedocs.io)
- [openEO process graph specification](https://processes.openeo.org)
