# Plugins

Open Geo Service is built to be extended. Add any data source, analysis or output format as
a plugin, and it runs on the same storage, catalog and processing engine as the built-in ones:
ingested, kept up to date, published and ready to use from every tool that reads the service.
No fork, no changes to the core, no waiting for a release.

<div class="grid cards" markdown>

-   ![Rainfall maps for three periods](../assets/plugins/raster.svg){ .extend-card__img .extend-card__img--raster }

    **Raster data sources**

    ---

    Maps that change over time, such as rainfall, temperature, vegetation or population.
    Describe where the data comes from, and the service downloads and updates it.

    [:octicons-arrow-right-24: Raster plugins](rasters.md)

-   ![District boundaries with health facilities](../assets/plugins/vector.svg){ .extend-card__img .extend-card__img--vector }

    **Vector data sources**

    ---

    Boundaries and places, such as districts, health facilities or settlements, from a
    health information system, a registry or any other source.

    [:octicons-arrow-right-24: Vector plugins](vectors.md)

-   ![A table with a value per row](../assets/plugins/table.svg){ .extend-card__img .extend-card__img--table }

    **Table data sources**

    ---

    Figures that are already summarised, such as station readings, survey results or
    model outputs. Often a spreadsheet is enough, with no code.

    [:octicons-arrow-right-24: Table plugins](tables.md)

-   ![A map turned into a new map by a function](../assets/plugins/processes.svg){ .extend-card__img .extend-card__img--processes }

    **Processes**

    ---

    Your own calculations, such as a health risk index, available to everyone who
    analyses data on the service.

    [:octicons-arrow-right-24: Process plugins](processes.md)

-   ![Four steps in a row](../assets/plugins/workflows.svg){ .extend-card__img .extend-card__img--workflows }

    **Workflows**

    ---

    A series of steps saved under a name, such as monthly rainfall per district, that
    anyone can run again in one go.

    [:octicons-arrow-right-24: Workflow plugins](workflows.md)

-   ![A chart sent to another system](../assets/plugins/exports.svg){ .extend-card__img .extend-card__img--exports }

    **Exports**

    ---

    Results delivered to the systems that use them, in the format each one reads, and
    to new systems as they are added.

    [:octicons-arrow-right-24: Export plugins](exports.md)

</div>

## Where each plugin fits

Data source plugins bring data in. Processes and workflows analyse it, and can store their
results as new datasets, such as rainfall anomalies, that stay up to date as their source
updates (see [Derived datasets](../datasets/derived-datasets.md)). Exports deliver the results. Everything in between, such as storage, versions, the catalog, regular updates and
who may see what, is handled by the service. The coloured boxes are the plugins you can add.

<div class="extend-diagram-wrap"><svg class="extend-diagram" viewBox="0 0 560 300" role="img" aria-label="Data comes in through raster, vector and table data source plugins. Open Geo Service stores, catalogs, updates and controls access to it. Processes and workflows read the data and write results back, and exports deliver results to other systems." xmlns="http://www.w3.org/2000/svg"><defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 Z" class="ed-head"/></marker><marker id="ah-start" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 Z" class="ed-head"/></marker></defs><g transform="translate(-160 0)"><rect class="" x="160" y="20" width="140" height="60" rx="10" fill="#147cd7"/><text class="" x="230" y="46.4" text-anchor="middle" font-size="14" font-weight="600" fill="#ffffff">Raster</text><text class="" x="230" y="63.4" text-anchor="middle" font-size="14" font-weight="600" fill="#ffffff">data source</text><path class="ed-line" d="M302,50 L352,95.0" marker-end="url(#ah)"/><rect class="" x="160" y="120" width="140" height="60" rx="10" fill="#16a34a"/><text class="" x="230" y="146.4" text-anchor="middle" font-size="14" font-weight="600" fill="#ffffff">Vector</text><text class="" x="230" y="163.4" text-anchor="middle" font-size="14" font-weight="600" fill="#ffffff">data source</text><path class="ed-line" d="M302,150 L352,150.0" marker-end="url(#ah)"/><rect class="" x="160" y="220" width="140" height="60" rx="10" fill="#0d9488"/><text class="" x="230" y="246.4" text-anchor="middle" font-size="14" font-weight="600" fill="#ffffff">Table</text><text class="" x="230" y="263.4" text-anchor="middle" font-size="14" font-weight="600" fill="#ffffff">data source</text><path class="ed-line" d="M302,250 L352,205.0" marker-end="url(#ah)"/><rect class="ed-core" x="356" y="20" width="168" height="260" rx="14"/><text class="ed-text" x="440" y="57.2" text-anchor="middle" font-size="15" font-weight="700">Open Geo Service</text><rect class="ed-chip" x="376" y="84" width="128" height="34" rx="8"/><text class="ed-text" x="440" y="105.5" text-anchor="middle" font-size="13" font-weight="400">Storage</text><rect class="ed-chip" x="376" y="130" width="128" height="34" rx="8"/><text class="ed-text" x="440" y="151.6" text-anchor="middle" font-size="13" font-weight="400">Catalog</text><rect class="ed-chip" x="376" y="176" width="128" height="34" rx="8"/><text class="ed-text" x="440" y="197.6" text-anchor="middle" font-size="13" font-weight="400">Updates</text><rect class="ed-chip" x="376" y="222" width="128" height="34" rx="8"/><text class="ed-text" x="440" y="243.6" text-anchor="middle" font-size="13" font-weight="400">Access</text><rect class="" x="580" y="20" width="140" height="60" rx="10" fill="#4f46e5"/><text class="" x="650" y="54.9" text-anchor="middle" font-size="14" font-weight="600" fill="#ffffff">Processes</text><path class="ed-line" d="M528,95.0 L576,50" marker-end="url(#ah)" marker-start="url(#ah-start)"/><rect class="" x="580" y="120" width="140" height="60" rx="10" fill="#ea580c"/><text class="" x="650" y="154.9" text-anchor="middle" font-size="14" font-weight="600" fill="#ffffff">Workflows</text><path class="ed-line" d="M528,150.0 L576,150" marker-end="url(#ah)" marker-start="url(#ah-start)"/><rect class="" x="580" y="220" width="140" height="60" rx="10" fill="#9333ea"/><text class="" x="650" y="254.9" text-anchor="middle" font-size="14" font-weight="600" fill="#ffffff">Exports</text><path class="ed-line" d="M528,205 L576,245" marker-end="url(#ah)"/></g></svg></div>

## Two ways to add a plugin

**In a folder on your instance.** Put the plugin's files in your instance's plugins folder. This
suits a plugin made for one instance, or a change to a built-in data source.

**As a package to install.** Publish the plugin as a package, and any instance can install it
with one command. This suits a plugin shared by several instances. See
[Plugin packages](packages.md).

A plugin can also replace a built-in one with the same id, so an instance can adjust what
ships with the service without changing it.

### Folder layout

Set `plugins_dir` in `geoservice.yaml` and put each kind of plugin in its own subfolder. An
installable package uses the same subfolders.

```
plugins/
├── rasters/      # .yaml templates + .py plugin classes
├── vectors/      # .yaml templates + .py @feature_provider functions
├── tables/       # .yaml templates (+ .py), schemas/ for columns
├── processes/    # .py @process functions
├── workflows/    # .json process graphs
└── exports/      # .py export plugins, each exposing `plugin`
```

Built-ins load first, then installed packages, then `plugins_dir`; a later plugin with
the same id replaces an earlier one. So an operator can put a dataset template in their own
`plugins/rasters/` or `plugins/vectors/` to replace a built-in or an installed package's one. A
replaced raster or vector dataset template is logged when it loads.

### When a change takes effect

- **Python code** (raster plugin classes, table plugins, processes and exports): restart the
  service. Python imports a module once per process. A vector provider in
  `plugins_dir/vectors/` is the exception: it is loaded again on each fetch.
- **Raster dataset templates** in `plugins_dir/rasters/`: read on each request, so a change
  needs no restart.
- **Vector and table dataset templates and table schemas**: kept in memory once read, so
  restart the service after changing one.
- **Workflows**: read on each request, so a change needs no restart.
- **A newly installed package**: restart the service, which looks for installed packages once
  per process.

## Share it

A data source that most instances can use belongs in Open Geo Service itself. See
[Contributing a data source](rasters.md#contributing-a-data-source) for the
checklist. A more specialised plugin works as well from `plugins_dir` or a
[plugin package](packages.md).
