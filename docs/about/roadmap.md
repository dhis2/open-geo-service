# Roadmap

The Open Geo Service has delivered its foundation. An instance fetches climate, Earth
Observation, population and boundary data for a country, keeps it current, stores it as open
files with a catalog any tool can read, computes new data from it with openEO processes and
workflows, and delivers the results to DHIS2 and Chap, on a schedule or when the data changes.

The focus now shifts from building the core platform to **integrating it with the DHIS2
ecosystem, hardening it for production, and broadening the data and analysis it offers.**

---

## Delivered

**Data**

- Built-in data sources: CHIRPS v3, ERA5-Land, ERA5-HEAT, WorldPop, ESA CCI land cover,
  Copernicus DEM, Copernicus CLMS NDVI, Overture Maps divisions and DHIS2 organisation units
- Three kinds of dataset: rasters, feature collections (boundaries and points) and tables
  (values per area and period)
- Keep datasets current: append new periods, and fetch preliminary periods again once they are
  final
- Add data sources, processes, workflows and exports as plugins, without forking

**Storage and catalog**

- Rasters as Zarr in Icechunk repositories, with multiscale pyramids for large areas; feature
  collections as GeoParquet, tables as Parquet
- A STAC catalog of every published dataset, written as a Portolan catalog, readable without
  the service
- The same data folder on a laptop, a server or an S3-compatible bucket
- Operational state (records, jobs, schedules, pipelines) in one SQLite database

**Processing and analysis**

- openEO for running and chaining processes, synchronously or as batch jobs, with the openEO
  Web Editor served by the instance
- Climate indices, the earthkit-meteo calculations, and Open Geo Service's own processes for
  aggregation to areas, normals and anomalies
- Named, reusable workflows, and derived datasets that are computed again when their input
  updates

**Automation and delivery**

- Scheduled sync, with retries and alerts
- Pipelines that run a workflow on each update and deliver the result to DHIS2 or a table
  dataset, with a dry run before going live and a history of every run

**Ways in**

- A web app with a map viewer, and pages to ingest, sync, schedule and deliver
- The Python client, openEO clients and an MCP server for AI assistants
- The GeoLibre plugin

**Access**

- Optional sign-in: named tokens for systems, and people through an OIDC provider, including
  DHIS2
- Datasets restricted to named readers in the same catalog as public ones

---

## Focus areas

These are the priorities for taking the Open Geo Service from a working platform to
production-ready shared infrastructure for the DHIS2 climate and health ecosystem. They
are largely parallel rather than strictly sequential.

### DHIS2 integration

- **DHIS2 Maps App** — render Open Geo Service layers and import aggregated values
- **DHIS2 Climate App** — consume Open Geo Service datasets and aggregation directly
- **Chap Modelling Platform** — supply harmonised climate inputs to models
- DHIS2 apps that read Open Geo Service through a DHIS2 route

### Stability

- Harden ingestion, sync and job execution against partial failures
- Broaden automated test coverage, including integration tests against running instances
- Upgrades without manual steps on every kind of host

### Security and authentication

- Limits for anonymous callers and on the size of synchronous requests
- Results computed from restricted datasets kept restricted to the same readers

### Performance and scalability

- Faster ingestion and processing for large extents and long time ranges
- Scale-out execution for batch jobs, rather than a bigger machine

### Automation

- Recompute what a workflow needs beyond the periods that changed, such as normals, months
  from dekads and drought indices
- Save a workflow run so its dataset can be run again and kept current

### More datasets, processing and workflows

- Expand the built-in data sources: more sources, variables and resolutions
- More built-in analysis: exposure indices, standardised anomalies and drought indices
- More reusable workflows for common climate-and-health use cases

### Building competence and partnerships

- Build climate-data competence within HISP groups and country teams
- Grow partnerships with data providers and the wider climate / EO and DHIS2 communities

### Knowledge sharing

- Documentation, guides, and worked examples
- Training materials and presentations for implementers and analysts
