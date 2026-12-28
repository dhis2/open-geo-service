# Quick start

This is the fastest way to try Open Geo Service locally with the built-in datasets: start an
instance, then ingest and view data from the web interface.

!!! warning "Before you ingest real data"
    An open local trial is fine for public sample data. Before others use an instance, decide who
    may read, publish and run jobs, and turn on [authentication](../security/authentication.md).
    Who may read a dataset can change later: a [restriction](../security/restricting-data-access.md)
    applies to every version of the dataset. Who owns a saved workflow or a batch job is recorded
    when it is created: those created while authentication is off have no owner and stay with
    operators.

## Step 1: Start an instance

Set up and start an instance as the [instance guide](instance-guide.md) describes. To run the
service from its source code instead, see [Developer setup](developer-setup.md).

The service starts on `http://127.0.0.1:9000`. Open it in a browser — the overview reports what
the instance holds and links to the data sources you can ingest, the datasets you hold, and
the map viewer.

## Step 2: Ingest and view data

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
- **[Raster plugins](../plugins/rasters.md)** — add sources beyond the built-in templates.
