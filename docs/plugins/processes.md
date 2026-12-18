# Process plugins

Open Geo Service ships with a large library of processes: the standard openEO ones, climate
indices, meteorological calculations and its own (see [Processes](../analysis/processes.md)).
When the one you need is missing, such as a national drought index or a disease risk model,
add it as a plugin. It is listed beside the built-in ones and used the same way, by name, in
openEO, the openEO Web Editor, [workflows](workflows.md),
[derived datasets](../datasets/derived-datasets.md) and pipelines that deliver results to other systems.

## Write a process

A process is a Python function decorated with `@process`, in a file in `plugins_dir/processes/`
or in a [plugin package](packages.md). It takes and returns xarray data, and
appears at `GET /processes`, callable by its `process_id` in any process graph.

```python
# plugins/processes/indices.py
import xarray as xr
from open_geo_service.process import process


@process(summary="Precipitation anomaly relative to a baseline mean")
def precip_anomaly(pr: xr.DataArray, baseline: float = 0.0) -> xr.DataArray:
    """Deviation of precipitation from a long-term baseline mean."""
    return pr - baseline
```

The `@process` decorator derives the process id (function name), summary, parameter names, types, and defaults from the function signature and docstring. A parameter or result annotated `xr.DataArray` or `xr.Dataset` is described as a data cube, so clients and the openEO editor know to pass it one; `str`, `int`, `float` and `bool` are described as such, and any other annotation as any value. Use explicit metadata to override descriptions:

```python
@process(
    summary="Precipitation anomaly relative to a baseline mean",
    parameters={"baseline": {"description": "Long-term mean precipitation (kg m-2 s-1)."}},
)
def precip_anomaly(pr: xr.DataArray, baseline: float = 0.0) -> xr.DataArray: ...
```

A plugin process with the same id as an existing process overrides it. Restart the service to pick up new or changed process files. For built-in climate indices, see [Climate indices](../analysis/climate-indices.md), and to change one, [Customise a climate index](#customise-a-climate-index).

## Customise a climate index

The xclim climate indices are registered as processes automatically. To change one's defaults
or documentation on your instance, put a `@process` function with the same id in
`plugins_dir/processes/`; it replaces the built-in one.

```python
# plugins/processes/climate_indices.py
import xarray as xr
import xclim.compute
from open_geo_service.openeo.xclim_processes import call_with_ogs_time_dim
from open_geo_service.process import process


@process(summary="Dry spell maximum length (Rwanda threshold)")
def dry_spell_max_length(pr: xr.DataArray, thresh: str = "0.5 mm", freq: str = "MS") -> xr.DataArray:
    """Longest run of dry days, with a lower threshold suited to Rwanda's dry season definition."""
    return call_with_ogs_time_dim(xclim.compute.dry_spell_max_length, pr, thresh=thresh, window=1, freq=freq)
```

Open Geo Service names a cube's time dimension `t`, while xclim requires `time`.
`call_with_ogs_time_dim` renames it on the way in and back on the result; calling xclim directly
on a cube fails with `KeyError: 'time'`.

## Scientific libraries available to your process

These are declared dependencies of the server, so you can import them in a plugin process without adding anything to your instance's `pyproject.toml`:

| Library | Use it for |
|---|---|
| [xarray](https://docs.xarray.dev) | The cube type every process takes and returns |
| [numpy](https://numpy.org), [pandas](https://pandas.pydata.org) | Array and time-series primitives |
| [xclim](https://xclim.readthedocs.io) | Peer-reviewed climate indices, already exposed as processes (see [Climate indices](../analysis/climate-indices.md)) |
| [earthkit](https://earthkit.ecmwf.int) | ECMWF's toolkit: `earthkit.transforms` (climatologies, anomalies, deaccumulation), `earthkit.meteo` (thermodynamics, wind) |
| [rioxarray](https://vylor.github.io/rioxarray/), [metpy](https://unidata.github.io/MetPy) | Raster/CRS operations and meteorological calculations |

Anything outside this list belongs in your own instance's dependencies — the plugin that ships the import owns it. A missing library does not stop the service from starting. If the module imports it at the top of the file, the module fails to load: the error is logged and its processes are missing from `GET /processes`. If the function imports it, the process is listed at `GET /processes` and fails when it runs. Declaring the dependency is the only reliable fix.

## Choosing between a standard process and a library

Reach for the standard openEO process first. They are available out of the box, and they are what every openEO client, tutorial and process graph already speaks — a locally named equivalent fragments that vocabulary.

- **openEO names it** → use it. Temporal and spatial aggregation, reductions, resampling, and the `mean`/`median`/`sd`/`quantiles` reducers are all standard: `aggregate_temporal`, `aggregate_temporal_period`, `aggregate_spatial`, `reduce_dimension`, `resample_cube_temporal`.
- **openEO does not name it** → wrap a library in a `@process` function. Climatological normals, anomalies and deaccumulation have no standard equivalent, which is why they exist here as named processes.

This is also why the two libraries are surfaced differently. xclim's indicators and earthkit-meteo's thermodynamic functions are auto-registered, so they appear in `GET /processes` individually — each is a distinct scientific quantity openEO does not define. earthkit-transforms is deliberately *not* auto-registered: most of it duplicates the standard aggregation processes, and its public functions are decorator-wrapped down to `(*args, **kwargs)`, leaving no signature from which to derive a usable process description. Call it from a hand-written `@process` instead, where you control the parameters and documentation.

## Units are part of the contract

Processes that wrap unit-sensitive physics should validate their inputs rather than trust them. Stored variables are CF-stamped from the `units` field of their dataset template, and those units are whatever the dataset declares — ERA5-Land temperature, for example, is converted to `degC` at ingest, while ECMWF library functions expect kelvin. Passing one for the other raises no error and produces a plausible, wrong number.

The auto-registered earthkit-meteo processes handle this for you: each reads the unit its upstream function documents, converts a compatible cube (`degC` → `K`, `hPa` → `Pa`, `km/h` or knots → `m/s`), and refuses a cube whose units are missing or incompatible. The check does not trust upstream docstrings to be well-formed: a parameter documented as taking a cube but carrying no unit the adapter can enforce is *refused registration* rather than quietly advertised as a plain number, and a small override table supplies units for known upstream documentation defects. If you write a process with the same sensitivity, do the same — and make sure your data sources declare `units`, since that is what makes the check possible.
