# Quick start

This is the fastest way to get an Open Geo Service instance running on Windows, macOS or Linux: set
it up, start it, then ingest and view data from the web interface. The only thing to install first is
[uv](https://docs.astral.sh/uv/getting-started/installation/).

!!! info "Developing Open Geo Service"
    If you are a developer and want to make core contributions to Open Geo Service, see
    [Developer setup](developer-setup.md).

## Step 1: Set up the environment

Create a new folder where you want your instance to live, and open a terminal in it.

Set up a virtual environment for your instance, specifying which Python version to use:

```bash
uv init --bare --python 3.12
```

Then add Open Geo Service, and which version to install:

```bash
uv add "open-geo-service[server,dhis2]==0.3.0"
```

This also installs the `geoservice` command, which we will use in the next steps.

## Step 2: Set up and configure the instance

An instance needs its configuration in `geoservice.yaml`, and a `plugins/` folder if you want to add
your own data sources, processes or workflows. You can create these by hand, following the
[instance guide](instance-guide.md), or let the `geoservice` command write a starting point:

```bash
uv run geoservice init
```

This also includes a `.env` file, to easily set your local environment variables for settings and
credentials, and a `.gitignore` for developers who keep the instance in git. Files that already exist
are left alone.

The new instance covers Sierra Leone, as an example, and you can start it as it is. For another area,
change these lines in `geoservice.yaml` before you download any data:

```yaml
extent:
  name: Sierra Leone
  bbox: [-13.5, 6.9, -10.1, 10.0]   # [xmin, ymin, xmax, ymax] in WGS84
  country_code: SLE                 # ISO 3166-1 alpha-3, required by some plugins
```

To find a bounding box, [bboxfinder.com](http://bboxfinder.com) is a useful tool. Give the instance
its own `id` and `name` too. The other fields are in the
[instance guide](instance-guide.md#configuration).

Some of the built-in data sources require a free user registration and API key, see
[Data source credentials](credentials.md).

## Step 3: Start the instance

```bash
uv run geoservice serve
```

The first start can take a minute or two. When the log says `Uvicorn running`, open
**`http://127.0.0.1:9000`** in a browser. The overview reports what the instance holds and links
to the data sources you can ingest, the datasets you hold, and the map viewer. Stop the instance with
Ctrl+C, and start it again after changing `geoservice.yaml` or `.env`.

!!! warning "Others on your network can open it too"
    To keep the instance to your own computer, set `HOST=127.0.0.1` in `.env`. See
    [Who can reach the instance](instance-guide.md#who-can-reach-the-instance).

## Step 4: Ingest and view data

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

- **[Instance guide](instance-guide.md)** — configure the instance, add plugins, upgrade it and run
  it on a server.
- **[Authentication](../security/authentication.md)** — decide who may read, publish and run jobs, before
  others use the instance or you ingest data that is not public.
- **[Using the web interface](../interfaces/web-interface.md)** — manage ingestion, sync, and the map viewer.
- **[Accessing data](../interfaces/accessing-data.md)** — discover and open datasets from Python or any tool.
- **[Raster plugins](../plugins/rasters.md)** — add sources beyond the built-in templates.
