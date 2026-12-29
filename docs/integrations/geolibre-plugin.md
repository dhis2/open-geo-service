# GeoLibre plugin

[GeoLibre](https://geolibre.app/) is a free, open-source, lightweight GIS that runs in the browser, on the desktop, and in Jupyter notebooks. The **Open Geo Service plugin** connects GeoLibre to a running Open Geo Service instance: it browses the instance's STAC catalog and renders its published GeoZarr datasets on an interactive map — taking the CRS, time axis, variable, colormap, and value range straight from the dataset's metadata, so nothing has to be entered by hand.

![The Open Geo Service plugin rendering a daily mean temperature anomaly over Norway in GeoLibre](../assets/geolibre-plugin.png)

It's a good way to explore an instance's data interactively without writing any code — pick a dataset, step through time, and click the map to read values.

## What you can do

- **Browse** any Open Geo Service instance's published datasets.
- **Render** a dataset on the map with its own default styling — projected national grids (e.g. seNorge on `EPSG:32633`) land in the right place automatically.
- **Step through time** with GeoLibre's time slider, at the dataset's own period type.
- **Read values** by clicking the map (click-to-value).

## Install

Two options:

- **From the GeoLibre plugin marketplace** — in GeoLibre go to **Settings → Manage Plugins**, find *Open Geo Service*, and install it.
- **From a downloaded zip** — grab the latest `open-geo-service-<version>.zip` from the plugin's
  [Releases](https://github.com/dhis2/geolibre-geoservice-plugin/releases) page, then in GeoLibre go to
  **Settings → Manage Plugins → Install from file** and select the zip.

## Use

1. Activate **Open Geo Service** from GeoLibre's **Plugins** menu.
2. In the panel, enter your Open Geo Service instance URL (e.g. `http://127.0.0.1:9000`, where `uv run geoservice serve` serves it) and click **Connect** — the map frames the instance's region.
3. Pick a dataset to draw it as a layer.
4. Step through periods with the **time slider** at the bottom of the map, adjust the **colormap** and **value range** in the panel, and **click the map** to read the value at a point.

## Notes

- The plugin needs a running Open Geo Service instance to connect to. It depends only on the
  instance's public HTTP contract, the STAC catalog under `/stac` and the Icechunk repository
  each collection links, so it works against any instance. Use plugin release 0.4.0 or later:
  earlier releases read rasters from `/zarr`, which Open Geo Service does not serve.
- A browser build of GeoLibre on another origin works as it is: the instance allows requests
  from any origin and exposes the headers a ranged read needs. Only a reverse proxy in front of
  the instance that strips those headers needs attention.

## Links

- **Plugin repository:** <https://github.com/dhis2/geolibre-geoservice-plugin>
- **GeoLibre:** <https://geolibre.app/>
