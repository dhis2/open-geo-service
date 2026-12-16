# Deliver

Data and results leave Open Geo Service in open forms, so the people and systems that use them
need nothing made for it: a catalog any STAC tool reads, files any Zarr, GeoParquet or Parquet
reader opens, and pipelines that send results to the systems where decisions are made.

| Who uses it | How it gets there |
| --- | --- |
| Anyone looking for data | The [catalog](../interfaces/stac-catalog.md): every published dataset, described in STAC and Portolan |
| Analysts in Python or a GIS | The files, opened from the catalog's links over HTTP ([Accessing data](../interfaces/accessing-data.md), [GeoLibre plugin](geolibre-plugin.md)) |
| A health information system or a model | A [pipeline](../automation/pipelines.md) that runs a workflow and delivers the result through an export, for example [to DHIS2 and Chap](dhis2-and-chap.md) |
| openEO clients and AI assistants | The result of a process or workflow, returned to the caller ([openEO](../analysis/openeo.md), [MCP](../interfaces/mcp.md)) |

<div class="grid cards" markdown>

-   :material-book-open-variant:{ .lg .middle } **The catalog**

    ---

    STAC documents in the shape of a Portolan catalog, beside the data, readable with or
    without the service.

    [:octicons-arrow-right-24: The catalog](../interfaces/stac-catalog.md)

-   :material-download-network:{ .lg .middle } **Accessing data**

    ---

    Find datasets in the catalog, and read them with Python and xarray.

    [:octicons-arrow-right-24: Accessing data](../interfaces/accessing-data.md)

-   :material-map-outline:{ .lg .middle } **GeoLibre plugin**

    ---

    Browse an instance's datasets and step through them on a map in GeoLibre, an
    open-source GIS.

    [:octicons-arrow-right-24: GeoLibre plugin](geolibre-plugin.md)

-   :material-export:{ .lg .middle } **Import to DHIS2 and Chap**

    ---

    A step-by-step setup of a pipeline that delivers values per district.

    [:octicons-arrow-right-24: Import to DHIS2 and Chap](dhis2-and-chap.md)

</div>

To send results somewhere Open Geo Service does not deliver to yet, write an
[export plugin](../plugins/exports.md).
