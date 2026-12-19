# Analysis

Turn the data on Open Geo Service into the figures a health programme needs: rainfall per
district and month, temperature anomalies against a 30-year normal, drought and heat indices,
the population living in each land-cover class. Analysis runs on the service, next to the
data, so nothing has to be downloaded first, and results can be stored as new datasets that
stay up to date or delivered to the systems that use them.

<div class="grid cards" markdown>

-   :material-function-variant:{ .lg .middle } **Processes**

    ---

    The steps of an analysis, from monthly totals and averages per district to
    meteorological calculations such as relative humidity.

    [:octicons-arrow-right-24: Processes](processes.md)

-   :material-graph-outline:{ .lg .middle } **Workflows**

    ---

    Ready-made analyses run by name: values per district for a health information system or a model, climate
    normals and anomalies.

    [:octicons-arrow-right-24: Workflows](workflows.md)

-   :material-cube-outline:{ .lg .middle } **openEO**

    ---

    The open standard all analysis runs on: connect a client, build a process graph and run
    it, now or as a background job.

    [:octicons-arrow-right-24: openEO](openeo.md)

-   :material-thermometer-water:{ .lg .middle } **Climate indices**

    ---

    Peer-reviewed drought, heat and rainfall indices, such as SPI and SPEI, each ready to
    run on the service's data.

    [:octicons-arrow-right-24: Climate indices](climate-indices.md)

-   :material-card-text-outline:{ .lg .middle } **Profiles per area**

    ---

    What each district is like and how it is changing: values from several tables side by
    side for one place, set by configuration.

    [:octicons-arrow-right-24: Profiles per area](profiles.md)

</div>

## Ways in

Analysis is available however you work:

- **The web app**: view data and results on the [map viewer](../interfaces/web-interface.md#the-map-viewer-appmap), and
  set up [pipelines](../automation/pipelines.md) that deliver results to other systems.
- **The openEO Web Editor**, served by the instance at `/openeo/`: build and run a process
  graph without code (see [Connecting](openeo.md#connecting)).
- **Python, R or JavaScript**: the openEO clients, and the [Python client](../interfaces/accessing-data.md#the-python-client)
  for reading datasets with xarray.
- **AI assistants**: ask in plain language for values at a place or per district, over time,
  through [MCP](../interfaces/mcp.md).

To add a process or workflow of your own, see [Plugins](../plugins/index.md).
