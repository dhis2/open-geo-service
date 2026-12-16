# Integrations

Open Geo Service delivers data and results to the systems where they are used, in the form
each one reads: a GIS for exploring data on a map, and a health information system or a model
that takes values per district.

| System | How it gets there |
| --- | --- |
| A GIS | The [GeoLibre plugin](geolibre-plugin.md) reads an instance's datasets from its catalog over HTTP |
| DHIS2 and Chap | A [pipeline](../automation/pipelines.md) runs a workflow and delivers the result through an export ([DHIS2 and Chap](dhis2-and-chap.md)) |

<div class="grid cards" markdown>

-   :material-map-outline:{ .lg .middle } **GeoLibre plugin**

    ---

    Browse an instance's datasets and step through them on a map in GeoLibre, an
    open-source GIS.

    [:octicons-arrow-right-24: GeoLibre plugin](geolibre-plugin.md)

-   :material-export:{ .lg .middle } **DHIS2 and Chap**

    ---

    A step-by-step setup of a pipeline that delivers values per district.

    [:octicons-arrow-right-24: DHIS2 and Chap](dhis2-and-chap.md)

</div>

Any other tool reads the data through the service's interfaces: the
[STAC catalog](../interfaces/stac-catalog.md), the files it links to
([Accessing data](../interfaces/accessing-data.md)), openEO and
[AI assistants](../interfaces/mcp.md). To deliver to a system that is not here, write an
[export plugin](../plugins/exports.md).
