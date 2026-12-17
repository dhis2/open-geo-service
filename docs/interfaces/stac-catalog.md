# STAC catalog

Every published dataset is described in a catalog that any tool can read, with or without Open
Geo Service. The catalog is plain files beside the data: [STAC](https://stacspec.org) documents
in the shape of a [Portolan](https://portolan.dev) catalog. A STAC browser, a Python
script or a GIS finds the datasets, what they hold, where they came from and under which
licence, and opens the data from the links.

## What it holds

- **A root catalog** (`catalog.json`) and a **sub-catalog per kind** of dataset: rasters,
  vectors and tables.
- **A collection per dataset** (`collection.json`): its name and description, its area and
  time range, its licence, a link to the source it was fetched from, a thumbnail, and links to
  the data itself: the Icechunk store of a raster, the GeoParquet and PMTiles files of a vector
  dataset with a map style, the Parquet file of a table.
- **A collection per profile**, in a `profiles` sub-catalog: its title and description, the
  tables and feature collections it is built from, their licences, and its Parquet file for each
  feature collection (see [Profiles per area](../analysis/profiles.md)).
- **A `README.md` and an `AGENTS.md`** beside each document, describing it for people and for
  AI agents.

Only published datasets are listed. The catalog is rewritten whenever a dataset changes, so it
is always current.

## Portolan

[Portolan](https://portolan.dev) is an open specification for publishing geospatial data as
cloud-native files with a STAC catalog, so data can be shared from a folder or a bucket without
a server in front of it. Open Geo Service writes its catalog with portolan-core, the Portolan
project's own writer, so the catalog follows the specification as it develops.

Portolan asks a few things of each dataset that Open Geo Service fills in from its dataset
template:

- **Where the data came from.** A dataset fetched from a source links the source's own page,
  from the template's `source_url`; a derived dataset links the datasets it was computed from.
- **Its licence**, from the template's `license`.
- **The host's address** and, for vector data, a map style beside its tiles. Both need the
  instance's public address (`GEOSERVICE_BASE_URL`), so set it on an instance whose catalog is
  meant to be read by others.

## Reading the catalog

The instance serves the catalog at `/stac/catalog.json`. The links between its documents and to
the data are relative, so a reader follows them from there to the data, with no other API to
learn. Links that leave the catalog, to a dataset's source, its licence and its providers, are
absolute. See [Accessing data](accessing-data.md) for Python and xarray, and the
[GeoLibre plugin](../integrations/geolibre-plugin.md) to view it on a map.

A restricted dataset is listed with its id and title and marked as restricted; its data is
served only to its named readers (see [Restricting data access](../security/restricting-data-access.md#private-data)). To
publish the catalog, serve it through the instance rather than copying the catalog folder to a
public host: the folder holds every dataset, unpublished and restricted ones included. Copying
the whole data folder is how an instance moves, not how its catalog is published.

How the catalog is written and laid out on disk is in
[Data folder layout](../reference/data-folder-layout.md#the-catalog).
