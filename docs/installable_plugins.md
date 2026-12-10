# Installable plugins

An installable plugin is a Python package that adds data sources, processes, workflows and
exports to any instance that installs it. Use one for a plugin you want to share across
instances and version on its own. For a plugin made for one instance, a folder on that instance
is simpler: see [Two ways to add a plugin](extensibility.md#two-ways-to-add-a-plugin).

## Package layout

A package can ship any combination of these folders, the same ones an instance's `plugins_dir`
holds. `rasters/`, `vectors/`, `tables/`, `processes/` and `exports/` can hold importable Python,
so each needs an `__init__.py`; `workflows/` and `tables/schemas/` hold only JSON or YAML and do
not:

```
example_geoservice_plugin/
  __init__.py
  rasters/
    __init__.py
    example.py           # your BaseDatasetPlugin subclass
    example.yaml         # raster dataset templates
  vectors/               # optional: vector dataset templates and their providers
    __init__.py
    example.yaml
    my_provider.py       # @feature_provider functions
  tables/                # optional: table templates and their plugins
    __init__.py
    example.yaml
    schemas/             # optional: table schemas
      example.yaml
  processes/             # optional: @process functions
    __init__.py
    my_process.py
  workflows/             # optional: openEO process graphs as JSON
    my_workflow.json
  exports/               # optional: export plugins
    __init__.py
    my_export.py         # exposes plugin = an instance of a BaseExportPlugin subclass
```

Each file follows the same rules as in `plugins_dir`: see [Raster data
sources](adding_custom_datasets.md), [Vector data sources](vector_data_sources.md), [Table data
sources](table_data_sources.md), [Processes](writing_processes.md),
[Workflows](writing_workflows.md) and [Export plugins](export_plugins.md). Moving a
`plugins_dir` plugin into a package is mostly moving its files and adding the entry point below.

## Declare the entry point

In the package's `pyproject.toml`, point an [entry point](https://packaging.python.org/en/latest/specifications/entry-points/)
in the `open_geo_service.plugins` group at the top-level package:

```toml
[project.entry-points."open_geo_service.plugins"]
example = "example_geoservice_plugin"
```

Declare `open-geo-service` as a dependency, but **do not** pin its VCS source — the consuming
instance decides which Open Geo Service revision to run:

```toml
dependencies = ["open-geo-service"]
```

The `ingestion.plugin` in a dataset template uses the class's **full dotted path** (not a
`plugins_dir`-relative one), since the package is installed:

```yaml
ingestion:
  plugin: example_geoservice_plugin.rasters.example.ExamplePlugin
```

## Install and discover

An operator installs the package, with no `plugins_dir` wiring:

```bash
uv add example-geoservice-plugin
```

Then restart Open Geo Service: it reads the installed entry points once per process. It finds
every package in the `open_geo_service.plugins` group and loads its raster, vector and table
dataset templates, its table schemas, its `@feature_provider` functions, its `@process`
functions, its workflows and its export plugins. The package's data sources then appear at
`GET /data-sources` and on the **Data sources** page, and can be ingested like any built-in one.

## Precedence

For each kind of plugin, Open Geo Service loads the built-in ones first, then installed packages,
then the instance's `plugins_dir`:

**built-in → installed plugins → instance `plugins_dir`**

So `plugins_dir` wins when two plugins have the same id: an operator can put a dataset template
in their own `plugins/rasters/` or `plugins/vectors/` to replace an installed package's one.
A replaced raster or vector dataset template is logged when it loads.

## Naming convention

- **Distribution name:** `<name>-geoservice-plugin`
- **Import package:** `<name>_geoservice_plugin`

For example, `senorge-geoservice-plugin` / `senorge_geoservice_plugin`.

## Example implementation

[open-geo-service-plugins](https://github.com/dhis2-chap/open-geo-service-plugins) is an
example implementation: one package of dataset templates, ingestion plugins, processes and
workflows, found through the `open_geo_service.plugins` entry point. Its plugins are experimental and
for testing: they follow `main` and can change without notice, so they are not meant for a
production instance.
