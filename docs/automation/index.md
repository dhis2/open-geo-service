# Automation

Open Geo Service can run work on its own instead of waiting for someone to start it. Two
mechanisms do this: **scheduled sync** keeps datasets up to date with their sources, and
**pipelines** run a workflow and deliver its result to another system. Both report failures,
retry, and pick up where they stopped after a restart.

## What starts what

| Trigger | What runs | Set up in |
| --- | --- | --- |
| A **schedule**, daily, weekly or monthly at the time you choose | A sync of one dataset: the service asks the source what is new since the last sync and fetches only that | [Scheduled sync](scheduled-sync.md) |
| A **dataset update**: a sync, an ingestion or a delivery changed stored data | Every pipeline that takes that dataset as input, over the periods that changed | [Pipelines](pipelines.md) |
| **By hand**, from the web interface or the API | A sync or a pipeline run | [Scheduled sync](scheduled-sync.md), [Pipelines](pipelines.md) |

The two chain: a schedule syncs monthly rainfall, the sync records an update, and the update
runs the pipeline that delivers rainfall per district. A derived dataset can follow its source
the same way, through a recipe (see
[Derived datasets](../datasets/derived-datasets.md#keep-a-derived-dataset-current-with-a-recipe)).

<div class="grid cards" markdown>

-   :material-calendar-sync:{ .lg .middle } **Scheduled sync**

    ---

    When to check each source, how many times to retry, and alerts to a webhook when a
    check keeps failing.

    [:octicons-arrow-right-24: Scheduled sync](scheduled-sync.md)

-   :material-pipe:{ .lg .middle } **Pipelines**

    ---

    A workflow, its inputs and a destination, run on each update or by hand, with checks,
    a dry run before going live and a history of every run.

    [:octicons-arrow-right-24: Pipelines](pipelines.md)

-   :material-lightning-bolt-outline:{ .lg .middle } **Dataset-update automation**

    ---

    What counts as an update, which runs it starts, and how jobs are retried and
    recovered after a restart.

    [:octicons-arrow-right-24: Dataset-update automation](dataset-updates.md)

</div>

The systems pipelines deliver to are under [Integrations](../integrations/index.md), and the other
ways to read data from the service under [Interfaces](../interfaces/web-interface.md).
