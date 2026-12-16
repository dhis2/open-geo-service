# Quick start

This is the fastest way to try Open Geo Service locally with the built-in datasets:
clone the repository, configure an extent, start the service, then ingest and view data
from the web interface.

!!! tip "Running a service for a country?"
    For an operational deployment — custom datasets, version pinning, configuration kept
    in its own repository — the [instance guide](instance-guide.md) is the recommended
    path. Most people running a real geoservice instance should start there. This quick start
    is for evaluating the service or developing against the core repository.

!!! warning "Before you ingest real data"
    An open local trial is fine for public sample data. Before others use an instance, decide who
    may read, publish and run jobs, and turn on [authentication](../security/authentication.md).
    Who may read a dataset can change later: a [restriction](../security/restricting-data-access.md)
    applies to every version of the dataset. Who owns a saved workflow or a batch job is recorded
    when it is created: those created while authentication is off have no owner and stay with
    operators.

## Prerequisites

- Python 3.12 or higher
- [uv](https://docs.astral.sh/uv/) for dependency management
- Git
- [Node.js](https://nodejs.org/) 22 or higher, to build the web interface and the openEO editor
- Make (`make` — available by default on macOS and most Linux distributions; on Windows use [WSL](https://learn.microsoft.com/en-us/windows/wsl/) or run the commands in the Makefile directly)

## Step 1: Clone and install

This quick start runs from a clone of the core repository, which is best for evaluating
the service or developing against it. To run an instance from the released PyPI package
instead — in its own repository, without cloning this one — follow the
[instance guide](instance-guide.md).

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
  country_code: SLE                   # ISO 3166-1 alpha-3, required for WorldPop

data_dir: ./data
```

`bbox` is required; `country_code` is needed for WorldPop downloads. To find a bounding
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

The service starts on `http://127.0.0.1:9000`. Open it in a browser — the overview reports what
the instance holds and links to the data sources you can ingest, the datasets you hold, and
the map viewer.

## Step 6: Ingest and view data

Open **Data sources** from the navigation and ingest your first dataset from its page.
CHIRPS3 (daily precipitation) requires no API key and is a good one to start with — open
it, enter a start date, and ingest (leave **Publish** checked). Progress streams live, and
the dataset's page opens when it finishes.

Then open **`http://127.0.0.1:9000/app/map`** to view it on the map, stepping through time with
the slider.

See [Using the web interface](../interfaces/web-interface.md) for a full walkthrough of the management
and map-viewer pages.

!!! note "Prefer the API?"
    Everything the interface does is also available over HTTP. To ingest, sync, discover,
    and open data programmatically, see [Accessing data](../interfaces/accessing-data.md) and the
    [API reference](../reference/api.md).

## Next steps

- **[Instance guide](instance-guide.md)** — set up a versioned instance repository for your
  country, with custom datasets and deliberate upgrades (the recommended path for operators).
- **[Using the web interface](../interfaces/web-interface.md)** — manage ingestion, sync, and the map viewer.
- **[Accessing data](../interfaces/accessing-data.md)** — discover and open datasets from Python or any tool.
- **[Adding custom datasets](../plugins/rasters.md)** — add sources beyond the built-in templates.
