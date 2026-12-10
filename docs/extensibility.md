# Extend Open Geo Service

Open Geo Service is built to be extended. Add any data source, analysis or output format as
a plugin, and it runs on the same storage, catalog and processing engine as the built-in ones:
ingested, kept up to date, published and ready to use from every tool that reads the service.
No fork, no changes to the core, no waiting for a release.

<div class="grid cards" markdown>

-   :material-grid:{ .lg .middle } **Raster data sources**

    ---

    Gridded data over time: rainfall, temperature, vegetation, population. Write
    `periods()` and `fetch_period()` and the service does the rest.

    [:octicons-arrow-right-24: Raster data sources](adding_custom_datasets.md)

-   :material-vector-polygon:{ .lg .middle } **Vector data sources**

    ---

    Boundaries and points: districts, health facilities, settlements. One function
    returns GeoJSON, stored as GeoParquet.

    [:octicons-arrow-right-24: Vector data sources](vector_data_sources.md)

-   :material-table:{ .lg .middle } **Table data sources**

    ---

    Data that arrives already counted: station series per district, survey results,
    model outputs. Declare the columns, map a file or an API onto them.

    [:octicons-arrow-right-24: Table data sources](table_data_sources.md)

-   :material-function-variant:{ .lg .middle } **Processes**

    ---

    Your own calculation as one Python function, callable from openEO, the openEO Web
    Editor and any process graph.

    [:octicons-arrow-right-24: Processes](writing_processes.md)

-   :material-graph-outline:{ .lg .middle } **Workflows**

    ---

    A chain of processes saved under a name, such as monthly rainfall per district, and
    reused by anyone with one call.

    [:octicons-arrow-right-24: Workflows](workflows.md#creating-a-workflow)

-   :material-export-variant:{ .lg .middle } **Exports**

    ---

    Results in the format another system reads. DHIS2 is built in; add your own
    renderer and destination.

    [:octicons-arrow-right-24: Exports](export_plugins.md)

</div>

## Where each plugin fits

Data source plugins bring data in. Processes and workflows compute on it. Exports take the
results out. Everything in between, including storage, versioning, the catalog, scheduled
updates and access, is the service's job.

```mermaid
flowchart LR
    src[(Upstream<br/>sources)] --> ds[Rasters<br/>Vectors<br/>Tables]
    ds --> cat[(Catalog)]
    cat --> calc[Processes<br/>Workflows]
    calc --> ex[Exports]
    ex --> out[DHIS2 and<br/>other systems]
```

## Two ways to add a plugin

=== "A folder on the instance"

    Put files in the matching subfolder of the instance's `plugins_dir` and restart the
    service; workflows are read on each request and need no restart. This is the way for a
    plugin that serves one instance, or to override a built-in.

    ```yaml
    # geoservice.yaml
    plugins_dir: ./plugins/
    ```

    ```
    plugins/
    ├── rasters/      # .yaml templates + .py plugin classes
    ├── vectors/      # .yaml templates + .py @feature_provider functions
    ├── tables/       # .yaml templates (+ .py), schemas/ for columns
    ├── processes/    # .py @process functions
    ├── workflows/    # .json process graphs
    └── exports/      # .py renderers, each exposing `plugin`
    ```

=== "An installable package"

    Package the same folders as a Python package and `uv add` it. Every instance that
    installs it gets the plugins, versioned on their own. This is the way to share a
    plugin across countries or organisations. See [Installable plugins](installable_plugins.md).

    ```bash
    uv add my-geoservice-plugin
    ```

Built-ins load first, then installed packages, then `plugins_dir`. A plugin with the same id
as an earlier one replaces it, so an instance can adjust a built-in data source or process
without touching the package.

## Share it

A data source that serves more than one country belongs in Open Geo Service itself. See
[Contributing a data source](adding_custom_datasets.md#contributing-a-data-source) for the
checklist.
