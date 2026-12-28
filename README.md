# Open Geo Service

An open-source platform that integrates data from many different sources to produce tailored climate services — to help make informed decisions, manage risks, and adapt to climate change.

> **Status: under active development.** APIs and data models may change without notice.

> **Renamed from Open Climate Service.** The package is now `open-geo-service` (module `open_geo_service`), the image `ghcr.io/dhis2/open-geo-service`, the CLI `geoservice`, the config file `geoservice.yaml` and the env vars `GEOSERVICE_*` (was `CLIMATE_SERVICE_*`). There are no aliases: update them together.

**Documentation: <https://open-geo-service.dhis2.org/>**

Each instance is configured for a specific country or region: it scopes all data extraction, processing, and storage to that spatial extent, draws from sources such as CHIRPS, ERA5, and WorldPop, stores outputs as GeoZarr, and exposes them through open standards (STAC, Zarr over HTTP, openEO). It runs independently of DHIS2 and can be deployed on local, cloud-hosted, or sovereign country infrastructure.

## Install

```bash
pip install open-geo-service            # client only — talk to an instance over HTTP
pip install open-geo-service[xarray]    # + open published rasters as xarray
pip install open-geo-service[tables]    # + read published tables and feature collections as (Geo)DataFrames
pip install open-geo-service[dhis2]     # + DHIS2 Web API client
```

The client, `[xarray]`, `[tables]` and `[dhis2]` extras install with `pip` on any platform.

> **Running a server?** Run an instance with **uv** or **Docker** — see [Run a server](#run-a-server), the [quick start](https://open-geo-service.dhis2.org/setup/quick-start/) (try it locally), and the [instance guide](https://open-geo-service.dhis2.org/setup/instance-guide/) (configuration, plugins, upgrades and deployment).

## Quick start (client)

```python
from open_geo_service import GeoService

service = GeoService("https://my-instance.example.org")
datasets = service.datasets()  # every published dataset, with its kind
rain = service.open_dataset("chirps3_precipitation_daily")  # a raster as xarray (needs the [xarray] extra)
rows = service.rows("cover_by_district")  # a table as a DataFrame (needs the [tables] extra)
```

## Run a server

With only [uv](https://docs.astral.sh/uv/getting-started/installation/) installed, on Windows, macOS or Linux:

```bash
mkdir my-geoservice
cd my-geoservice
uv init --bare --python 3.12
uv add "open-geo-service[server,dhis2]==0.3.0"
uv run geoservice init     # covers Sierra Leone until you change geoservice.yaml
uv run geoservice serve
```

The [quick start](https://open-geo-service.dhis2.org/setup/quick-start/) explains each step, and the [instance guide](https://open-geo-service.dhis2.org/setup/instance-guide/) covers running an instance for others.

## Documentation

- [Quick start](https://open-geo-service.dhis2.org/setup/quick-start/) — set up an instance and ingest data
- [Instance guide](https://open-geo-service.dhis2.org/setup/instance-guide/) — configure, upgrade and deploy an instance
- [Copy an instance's setup](https://open-geo-service.dhis2.org/setup/copy-an-instance/) — export the datasets, schedules and pipelines of one instance and apply them to another
- [Using the web interface](https://open-geo-service.dhis2.org/interfaces/web-interface/) — manage ingestion, sync, and the map viewer
- [Accessing data](https://open-geo-service.dhis2.org/interfaces/accessing-data/) — the STAC catalog, the [Python client](https://open-geo-service.dhis2.org/interfaces/python/) and the [JavaScript library](https://open-geo-service.dhis2.org/interfaces/javascript/)
- [openEO](https://open-geo-service.dhis2.org/analysis/openeo/) — process graphs, workflows, and exports
- [API reference](https://open-geo-service.dhis2.org/reference/api/)
- [Roadmap](https://open-geo-service.dhis2.org/about/roadmap/) · [Team](https://open-geo-service.dhis2.org/about/team/)

## Development

To set up a clone, see [Developer setup](https://open-geo-service.dhis2.org/setup/developer-setup/).

```bash
make sync   # install all dependencies (client + server + xarray)
make run    # start the dev server with hot reload
make lint   # ruff + mypy + pyright + import-linter
make test   # pytest on 2 workers; PYTEST_WORKERS=4 for more
make test-serial  # pytest in one process, to diagnose a failure
make test-integration  # fetch from every built-in data source; needs their keys
make test-s3-hosted  # the S3 tests against a hosted bucket named in .env
make build-app  # build the web interface (app/) into the package; needs Node.js 22
make build-openeo-editor  # build the openEO editor served at /openeo/; needs Node.js 22
```

Dependabot opens a weekly PR with the minor and patch updates of the Python dependencies, a separate PR for each major update, and one PR for GitHub Actions updates ([.github/dependabot.yml](.github/dependabot.yml)).

## License

BSD-3-Clause. The [openEO Web Editor](https://github.com/Open-EO/openeo-web-editor) served at `/openeo/` is Apache-2.0. `make build-openeo-editor` builds it from a pinned version, with its LICENSE, into `open_geo_service/openeo/editor/`; the Docker image and the published package include the build.
