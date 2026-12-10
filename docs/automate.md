# Automate

Set it up once, and Open Geo Service keeps going on its own: it checks each source for new
data, fetches it, computes the results that depend on it and delivers them to the systems that
use them. Nobody has to remember to run anything, and a failure is reported rather than
silently missed.

## How one update travels

1. **A schedule checks the source.** At the time you choose, daily, weekly or monthly, the
   service asks the source what it has published since the last sync, and fetches only that.
2. **Derived datasets follow.** A dataset computed from the one that changed, such as a
   rainfall anomaly, is computed again for the periods that changed.
3. **Pipelines deliver.** A pipeline on any of those datasets runs its workflow over the new
   periods and delivers the result, such as rainfall per district each month, to its
   destination.

Each step starts the next, so a new month of rainfall becomes an updated anomaly and a delivery
without anyone pressing a button. If a step fails, the service can post an alert to a webhook,
and again when it recovers.

<div class="grid cards" markdown>

-   :material-calendar-sync:{ .lg .middle } **Scheduled sync**

    ---

    When to check each source, how many times to retry, and alerts when a check keeps
    failing.

    [:octicons-arrow-right-24: Scheduled sync](scheduled_sync.md)

-   :material-update:{ .lg .middle } **Derived datasets**

    ---

    Results such as normals and anomalies, stored as datasets and computed again when
    their source updates.

    [:octicons-arrow-right-24: Derived datasets](derived_datasets.md)

-   :material-pipe:{ .lg .middle } **Pipelines**

    ---

    A workflow, its inputs and a destination, run on each update or by hand, with checks,
    a dry run before going live and a history of every run.

    [:octicons-arrow-right-24: Pipelines](app.md#the-pipeline-pages-apppipelines)

-   :material-lightning-bolt-outline:{ .lg .middle } **Dataset-update automation**

    ---

    What counts as an update, which runs it starts, and how jobs are retried and
    recovered after a restart.

    [:octicons-arrow-right-24: Dataset-update automation](workflow_automation.md)

</div>

For a step-by-step setup of a pipeline that delivers values per district, see
[Import to DHIS2 and Chap](importing_to_dhis2.md).
