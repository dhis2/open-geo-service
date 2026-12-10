# Extend Open Geo Service

Open Geo Service is built to be extended. Add any data source, analysis or output format as
a plugin, and it runs on the same storage, catalog and processing engine as the built-in ones:
ingested, kept up to date, published and ready to use from every tool that reads the service.
No fork, no changes to the core, no waiting for a release.

<div class="grid cards" markdown>

-   ![Rainfall maps for three periods](assets/extend/raster.svg){ .extend-card__img .extend-card__img--raster }

    **Raster data sources**

    ---

    Maps that change over time, such as rainfall, temperature, vegetation or population.
    Describe where the data comes from, and the service downloads and updates it.

    [:octicons-arrow-right-24: Raster data sources](adding_custom_datasets.md)

-   ![District boundaries with health facilities](assets/extend/vector.svg){ .extend-card__img .extend-card__img--vector }

    **Vector data sources**

    ---

    Boundaries and places, such as districts, health facilities or settlements, from a
    health information system, a registry or any other source.

    [:octicons-arrow-right-24: Vector data sources](vector_data_sources.md)

-   ![A table with a value per row](assets/extend/table.svg){ .extend-card__img .extend-card__img--table }

    **Table data sources**

    ---

    Figures that are already summarised, such as station readings, survey results or
    model outputs. Often a spreadsheet is enough, with no code.

    [:octicons-arrow-right-24: Table data sources](table_data_sources.md)

-   ![A map turned into a new map by a function](assets/extend/processes.svg){ .extend-card__img .extend-card__img--processes }

    **Processes**

    ---

    Your own calculations, such as a health risk index, available to everyone who
    analyses data on the service.

    [:octicons-arrow-right-24: Processes](writing_processes.md)

-   ![Four steps in a row](assets/extend/workflows.svg){ .extend-card__img .extend-card__img--workflows }

    **Workflows**

    ---

    A series of steps saved under a name, such as monthly rainfall per district, that
    anyone can run again in one go.

    [:octicons-arrow-right-24: Workflows](workflows.md#creating-a-workflow)

-   ![A chart sent to another system](assets/extend/exports.svg){ .extend-card__img .extend-card__img--exports }

    **Exports**

    ---

    Results delivered to the systems that use them. DHIS2 is built in, and other
    systems can be added.

    [:octicons-arrow-right-24: Exports](export_plugins.md)

</div>

## Where each plugin fits

Data source plugins bring data in. Processes and workflows analyse it. Exports deliver the
results. Everything in between, such as storage, versions, the catalog, regular updates and
who may see what, is handled by the service.

```mermaid
flowchart LR
    src[(Data<br/>providers)] --> ds[Data<br/>sources]
    ds --> cat[(Catalog)]
    cat --> calc[Analysis]
    calc --> ex[Exports]
    ex --> out[DHIS2 and<br/>other systems]
```

## Two ways to add a plugin

**In a folder on your instance.** Put the plugin's files in your instance's plugins folder. This
suits a plugin made for one country, or a change to a built-in data source.

**As a package to install.** Publish the plugin as a package, and any instance can install it
with one command. This suits a plugin shared across countries or organisations. See
[Installable plugins](installable_plugins.md).

A plugin can also replace a built-in one with the same name, so an instance can adjust what
ships with the service without changing it.

### Folder layout

Set `plugins_dir` in `geoservice.yaml` and put each kind of plugin in its own subfolder,
then restart the service (workflows are read on each request). An installable package
uses the same subfolders.

```
plugins/
├── rasters/      # .yaml templates + .py plugin classes
├── vectors/      # .yaml templates + .py @feature_provider functions
├── tables/       # .yaml templates (+ .py), schemas/ for columns
├── processes/    # .py @process functions
├── workflows/    # .json process graphs
└── exports/      # .py renderers, each exposing `plugin`
```

Built-ins load first, then installed packages, then `plugins_dir`; a later plugin with
the same id replaces an earlier one.

## Share it

A data source that serves more than one country belongs in Open Geo Service itself. See
[Contributing a data source](adding_custom_datasets.md#contributing-a-data-source) for the
checklist.
