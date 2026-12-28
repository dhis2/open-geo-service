# Developer setup

This page is for developing Open Geo Service itself: clone the repository, configure an extent and
start the service from the source. To run an instance, follow the [quick start](quick-start.md)
instead.

## Prerequisites

- Python 3.12 or higher
- [uv](https://docs.astral.sh/uv/) for dependency management
- Git
- [Node.js](https://nodejs.org/) 22 or higher, to build the web interface and the openEO editor
- Make (`make` — available by default on macOS and most Linux distributions; on Windows use [WSL](https://learn.microsoft.com/en-us/windows/wsl/) or run the commands in the Makefile directly)

## Step 1: Clone and install

```bash
git clone https://github.com/dhis2/open-geo-service.git
cd open-geo-service
make sync
```

## Step 2: Build the web interface and the openEO editor

```bash
make build-app
make build-openeo-editor
```

The clone holds their sources, not their builds, so without this step `/app/` and `/openeo/`
answer 503. Each build downloads its packages from npm and takes a few minutes; run them again
after pulling changes to `app/` or `openeo-editor/`. The Docker image and the published package
include both builds.

## Step 3: Configure the spatial extent

The repo includes `geoservice.yaml.example` with Sierra Leone as a starting point.
Copy it to `geoservice.yaml` (which is gitignored, so your local extent stays out of
version control) and replace the entry with your area of interest:

```bash
cp geoservice.yaml.example geoservice.yaml
```

```yaml
id: sierra-leone-geo-service
name: Sierra Leone Geo Service

extent:
  name: Sierra Leone
  bbox: [-13.5, 6.9, -10.1, 10.0]   # [xmin, ymin, xmax, ymax] in WGS84
  country_code: SLE                   # ISO 3166-1 alpha-3, required by some plugins

data_dir: ./data
```

`bbox` is required; `country_code` is required by some plugins. To find a bounding
box, [bboxfinder.com](http://bboxfinder.com) is a useful tool. For the full list of
configuration fields, see the [instance guide](instance-guide.md#step-4-configure-the-instance).

## Step 4: Configure environment variables

```bash
cp .env.example .env
```

`GEOSERVICE_CONFIG=./geoservice.yaml` is already set, and the remaining defaults
are enough to run the API and ingest CHIRPS3 and WorldPop data. Other data sources need a
free provider key: see [Data source credentials](credentials.md).

## Step 5: Start the service

```bash
make run
```

The service starts on `http://127.0.0.1:9000`, and restarts when the code or a template changes. To
work on the web interface with live reload, see [The web app](../reference/web-app.md#working-on-it).
