# Scheduled sync

A schedule keeps a dataset current on its own: at the time you choose, every day, week or
month, Open Geo Service asks the data source what is new since the last sync and fetches only
that. Set a schedule up on the dataset's page in the [web app](../interfaces/web-interface.md#the-schedules-page-appschedules),
or through the `/schedules/sync` API. Each dataset has at most one schedule.

## Turn the clock on

The instance clock is switched on, with its timezone, in `geoservice.yaml`:

```yaml
scheduler:
  enabled: true
  timezone: UTC
```

The configuration is read at startup. UTC is the default and is recommended for checks that
follow upstream publication times. The schedules themselves are kept in the state database
([data folder layout](../reference/data-folder-layout.md#the-state-database)), not in the configuration;
changing them takes effect without a restart.

## Set up a schedule

The dataset must already have been ingested. On the dataset page, the Sync panel has two tabs:
**Sync now** and **Schedule**. On the Schedule tab, choose **Every day**, **Every week**, or
**Every month**, then set a check time in `scheduler.timezone`. Custom cron remains available
under **Custom (advanced)**: a standard five-field expression interpreted in the configured
IANA timezone. A stored schedule cannot set its own timezone.

The page suggests daily checks for hourly, daily and weekly data; weekly checks for dekadal
and monthly data; and monthly checks for yearly data. These are starting points, **not**
publication dates: the dataset period describes what a value represents, while the upstream
source may publish that value later. Choose a check time after its usual release, or check
more often if its delay varies. A check submits a native sync job; if nothing new is available,
the job completes without changing the dataset. Monthly presets use days 1–28 so they do not
skip shorter months. Neither the preset nor a custom cron changes which source periods the
sync engine ingests.

The **Schedules** page lists everything on the clock and pauses, resumes or deletes any saved
schedule. Pausing keeps the schedule and stops it firing.

The same through the API:

| Method and path | Effect |
| --- | --- |
| `GET /schedules` | Everything on the clock with runtime status, each row with its `kind` |
| `GET /schedules/sync/{dataset_id}` | One dataset's effective sync schedule and status |
| `POST /schedules/sync` | Add a stored sync schedule: `dataset_id`, `cron`, `publish`, `max_attempts`, `enabled`; answers `201` with the schedule in `Location` |
| `PUT /schedules/sync/{dataset_id}` | Change a stored sync schedule; settings left out of the body are kept |
| `POST /schedules/sync/{dataset_id}/pause`, `/resume` | Flip the pause switch |
| `DELETE /schedules/sync/{dataset_id}` | Remove a stored sync schedule |

A dataset that is static, a forecast stored by the date it predicts, or without a registered data
source is refused with the reason, and the dataset page shows that reason instead of the schedule
form. The target must have been ingested for a check to submit a sync; a stored schedule for
a dataset not yet ingested is saved and its checks finish as `not_materialized` until it is.

Changing schedules changes when data moves into the instance, and a sync can refresh derived
datasets and run the pipelines on them, including live deliveries. These routes need the operator
tier (see [Authentication](../security/authentication.md)), and are closed on a reader.

## Inspect status

`GET /schedules`, and the Schedules page, report for each schedule its next check, latest
enqueue outcome, message, and submitted native job ID. This status does not mirror the terminal
job state; follow `links.last_job`, which leads to `GET /ingestions/jobs/{job_id}`, and poll it.
Every due check creates a native job, including checks that finish without finding new periods.

A check that falls during a restart is not replayed; the next check catches up, since a sync
fetches everything new since the last one. How the clock runs, reloads and reports across
processes is in [Automation internals](automation-internals.md#scheduled-sync).

## Failure alerts

Open Geo Service can post to a webhook when a scheduled sync or a pipeline starts failing, and again when
that ends. Set the URL in `geoservice.yaml`:

```yaml
notifications:
  webhook_url: ${GEOSERVICE_WEBHOOK_URL}
```

Open Geo Service sends an HTTP JSON POST. A directly compatible receiver displays the `text` field, ignores
fields it does not recognise, and carries its authentication in the webhook URL, because custom
headers cannot be configured. Slack and Mattermost incoming webhooks meet this contract. Strict
receivers, and services that require their own payload format such as Google Chat, Microsoft
Teams and Discord, need a small relay that translates the request.

Each schedule and each pipeline posts once when it starts failing and once when that ends, not
once per failure: a daily sync that keeps failing alerts on the first morning only.

A scheduled sync fails when its job fails after its last attempt, and also when its check fails
before any job exists: the check errors, the dataset has not been ingested, or the clock refuses
the schedule when it loads it (an unknown data source, a cron it cannot read). Such a check is
recorded as a failed job, so it shows in the jobs list too; a check that fails the same way
again links that job rather than adding another. The schedule recovers when a sync
job next succeeds.

A pipeline run fails when its job cannot be submitted, its workflow job errors or disappears, or
its delivery fails or ends partial, rejected or unknown; it succeeds when the delivery is
confirmed or validated. A cancelled job is neither. The pipeline is failing while it has a failed
run that no newer successful run superseded. It recovers when a newer run succeeds. It is
resolved when every failure since the last success is a delivery that ended unconfirmed and an
operator has acknowledged each of them. A submission or workflow-job failure stays open until a
newer run succeeds, and acknowledging an older run while a newer one still fails changes nothing.

The body is JSON, posted with the header `Idempotency-Key` set to the outcome's event id:

```json
{
  "status": "failed",
  "event": "8f1c...:0",
  "time": "2026-11-06T06:00:12+00:00",
  "automation": "pipeline",
  "id": "rainfall-to-dhis2",
  "link": "https://geoservice.example.org/pipelines/rainfall-to-dhis2",
  "run": "8f1c...",
  "details": "https://geoservice.example.org/pipelines/rainfall-to-dhis2/runs/8f1c...",
  "stage": "delivery",
  "message": "DHIS2 refused the payload",
  "text": "Pipeline 'rainfall-to-dhis2' failed at delivery: DHIS2 refused the payload https://geoservice.example.org/pipelines/rainfall-to-dhis2"
}
```

`status` is `failed`, `recovered` (a run succeeded) or `resolved` (an operator acknowledged the
failure, which is not a success; only pipelines have this). A receiver that only opens and closes
alerts can treat `recovered` and `resolved` alike. `automation` is `pipeline` or `schedule`; a scheduled sync
names its `job` instead of a `run`. `text` is the one-line summary that chat tools show. Links
are absolute when `GEOSERVICE_BASE_URL` is set, and paths otherwise; either way they carry
the deployment prefix, the base URL's path or else `ROOT_PATH`.

The outcomes are durable events, persisted with the job or run that reached them, and each alert
is queued in the state database before it is posted. An alert the receiver does not
answer with 2xx is retried on the 15-minute maintenance interval with a growing delay, for about
five hours. Each schedule's and pipeline's alerts arrive in order, and one that is refused holds
up only its own. A failure alert given up on drops the alert that would end it too, so a
receiver never gets a recovery or resolution alone; a later failure is still posted. After a restart, outcomes that no process decided are decided then.
Outcomes from before the webhook was first configured are not posted. A reader posts
nothing.

## Where the clock runs

Only the writer runs the clock (see
[One writer per instance](../setup/instance-guide.md#one-writer-per-instance)). A reader
(`role: reader`) never starts its scheduler. Use a writer, such as a private worker, to maintain
data served by a public reader.

## What can be scheduled

Scheduled sync supports previously ingested historical or otherwise append/rematerialize
datasets, and forecasts stored one run per issue time (such as GEFS), where each new run is an
append. A static entry, or a forecast stored by the date it predicts, is skipped and remains
visible in `GET /schedules` with an error, without preventing unrelated API routes from starting.
Refreshing a forecast stored by date requires replacing an overlapping forward window, not merely
appending periods after the latest stored timestamp.

A successful sync records a dataset update, which can refresh derived datasets and run the
pipelines on them; see [Dataset-update automation](dataset-updates.md).
