# Automation internals

How scheduled sync, pipelines and dataset-update automation work underneath, for an operator
diagnosing a problem and for a developer changing them. To set them up, see
[Scheduled sync](scheduled-sync.md), [Pipelines](pipelines.md) and
[Dataset-update automation](dataset-updates.md).

## Scheduled sync

### How a due schedule runs

The scheduler is a clock only: planning, retries, execution, progress, and restart recovery
remain owned by the native Open Geo Service job service. When a schedule becomes due,
APScheduler queues work through the same native job path as an asynchronous
`POST /sync/{dataset_id}` request and returns immediately. Planning and synchronization happen
in the native queue. An up-to-date check therefore completes as a normal no-op job record
instead of doing upstream work in the clock callback.

Scheduled work uses the same native job pool as manual ingestion and sync requests. Scheduling
does not change that pool's concurrency. An active manual ingestion or sync for the same dataset
suppresses duplicate scheduled submission; the per-store lock remains the final write-safety
boundary.

APScheduler job ids are stable, `dataset-sync:<dataset_id>`, so a reload adds, replaces and
removes jobs rather than rebuilding the clock. Missed fires are not replayed: the job store is in
memory, so a fire that falls into a restart is lost, and the next fire catches up because the
sync plans from the store.

### Reloading the clock

Schedules are rows in the state database
([data folder layout](../reference/data-folder-layout.md#the-state-database)), one per dataset.

- Every change reloads the clock. The reload reads the stored schedules, then resolves every
  effective entry's dataset and builds its trigger, before any job is touched. When a stored
  schedule cannot be read, the previous schedules stay in force and `GET /schedules` reports
  `reload_error` until the cause is fixed. An entry whose dataset no longer resolves is taken off
  the clock and listed with the reason, so no job keeps firing with settings the status no longer
  shows. If the clock itself refuses a sound plan, the previous jobs are put back and the error
  says so; should that fail too, the error says the clock may run settings the list does not
  show.
- If a save or delete persists but that reload fails, the API answers 409 with an explicit
  stored-versus-applied result; the page shows the failure rather than claiming the clock
  accepted it. The previous clock plan stays in force until a successful reload.
- A change made through another process reaches the clock. The process that runs the clock
  compares a digest of the schedules table every 30 seconds and reloads when it changed, so a
  change written by another process on the same data folder takes effect within 30 seconds. The
  request's own process reloads at once. Every process, with or without the clock, compares the
  digest before it lists schedules, so a reader's page and API show a change saved elsewhere
  straight away.
- A stored schedule that cannot be read is reported, not hidden. Listings carry `reload_error`
  with the reason, and writes answer 503 with it, until it is fixed.
- `effective` on a listed entry means enabled: the entry the clock would run. `registered` means
  a clock job exists for it in this process now, which also needs the scheduler enabled and the
  dataset to resolve.

A `scheduler.dataset_sync` block in `geoservice.yaml` is rejected at startup: schedules are
stored in the state database, and only `scheduler.enabled` and `scheduler.timezone` stay in YAML.

### Status across processes

The process that runs the clock records each check's result, and a heartbeat every 30 seconds,
in the state database. Every process on the same data directory reports from it, so a public
reader beside a private worker shows the worker's checks, and the clock's own process still
shows them after a restart. `enabled` and `running` describe the answering process; `clock` says
whether a clock runs on the data directory, whether it is this process (`here`) and when it last
reported (`beat_at`), and is `null` when none has reported in the last 90 seconds. Which host and
process run it stays in the database. A process that does not run the clock computes the next
check from the cron, in the timezone the clock reports, and only while a clock reports, since
otherwise nothing fires.

Native job history is kept in the state database, one row per job, so a job's progress write
costs the same however many jobs there are.

### Other kinds of schedule

Sync schedules sit under `/schedules/sync` because they are keyed by the dataset they sync, one
per dataset. Another kind of schedule would get its own path under `/schedules` and appear in the
same listing. Automation does not do cross-service orchestration, distributed leader election or
forecast-window refresh.

## Pipeline runs and deliveries

### How a run is submitted and delivered

Every run goes through one path, whoever starts it: **Run once** over a chosen interval, **Run
again** for a failed run, and a source dataset update for a pipeline whose policy is `on_update`.
The run is stored with its interval, trigger, workflow arguments, bindings and deterministic job
id before the job is created, then submitted as an openEO batch job of the workflow saved through
the pipeline's export. The workflow is frozen into that graph: the call, and any workflow it
calls, is inlined from the registry as it was when the run was submitted, with declared defaults
applied, so a queued or retried job runs the definition that was approved even if the workflow is
edited meanwhile. When the job finishes, its result is delivered through the same delivery path
as `POST /exports/{id}`, under the run's idempotency key, so a repeated completion or a restart
does not deliver twice.

### Recovery and retries

Open Geo Service recovers the automatic states at startup and every 15 minutes: it submits
pending runs, hands off finished jobs whose completion was missed, records jobs that ended
without a result, retries transient hand-off failures, and releases held deliveries that have
become eligible. A failure is permanent when repeating it can only fail the same way: an HTTP 4xx
refusal (a changed export, a missing result, a reused key) or an invalid value. A 408, 425 or
429, a conflict that only says the job's result or the export is busy right now, and any other
error (the store, a lock, the network) are retried within the bound.

### Send again

Retries never send twice. A hand-off is retried under the run's one idempotency key, which the
delivery framework reserves before it queues anything, so a repeated hand-off returns the
delivery already queued. A run counts as delivered only when its delivery job confirms it; until
then it stays in the history. **Send again** is the only way a payload is sent a second time: an
operator action, only for a delivery that ended unconfirmed (`failed`, `rejected`, `partial`,
`unknown`, `cancelled`), only where the destination plugin declares that a repeat is harmless
(`redelivery_safe`; DHIS2 imports with `CREATE_AND_UPDATE`, which overwrites the same values), and
under a new key. Elsewhere it is refused: check what arrived at the destination, then acknowledge
the delivery or run the interval again. **Send again** checks everything first (the outcome, the
destination, the source job, and whether the pipeline may deliver now: a live run needs the
pipeline live) and records the new round only together with the delivery that opens it, so a
refusal leaves the earlier delivery exactly as it was. If sending fails after those checks, the
earlier delivery is kept and only the error is noted; the next attempt reuses the same new key,
so a delivery the framework had already reserved is found rather than sent twice.

### The update checkpoint

Each pipeline keeps a durable checkpoint of the updates it has decided on, written in the same
write as the run an update starts (what each decision means is in
[Pipelines](pipelines.md#runs-on-dataset-updates)).

At startup Open Geo Service decides any persisted update a pipeline missed, then moves the
checkpoint forward only to the earliest of: the start of that pass, the creation of any ingestion
still running, and any update still being retried; less 15 minutes. An ingestion's update carries
its completion time, which is never earlier than the job's creation, so an update from a job that
was running or not yet created at that pass is always after the checkpoint, however late it
arrives. The 15 minutes cover the moment between an update's time being taken and its record
being written, for work recorded inline rather than through a queued job. An update can be
missed only if that moment exceeds 15 minutes, or if instances sharing a data directory disagree
on the time by more than that; such an update, when it arrives, is listed as arriving after the
checkpoint rather than lost silently. Exactly once is therefore not unconditional: at most once
always holds, at least once holds within those limits. Updates are read from both job stores, the
native one (ingestion and sync) and the openEO one (a published derived dataset), neither of
which has a cursor, so the startup pass reads them once, as workflow automation does; the
checkpoint makes each pipeline skip decided updates without further work. An openEO job's update
needs no unfinished-job bound: its time is taken inside the store write that records it.

### Pipeline records and the API

A pipeline's export id is its own id, so pipeline ids are also the named export ids. Pipelines
are rows in the state database; every change is a read-modify-write in one write transaction, and
an edit names the revision it was based on, so a stale edit is refused rather than overwriting a
newer one. A check, dry run or mode switch computed while the pipeline changed is refused too,
and only a validation of the current revision publishes the pipeline's export. The run history
keeps the newest 50 runs, and every older run until it is delivered or run again: a run that is
pending, running, held, failed or ended without a result stays, whatever its age. A run's process
graph is kept only until its job holds it.

The API offers what the page does: `POST /pipelines` to create and `PUT /pipelines/{id}` to
change (with the `revision` it read), `DELETE /pipelines/{id}`, `POST /pipelines/{id}/validate`,
`POST /pipelines/{id}/dry-run` and `POST /pipelines/{id}/runs` with `start` and `end` (and `mode`
for a run; periods named as the source dataset names them, such as `2025`, `2025-03`, `2025-W05` or
a date, and a run covers the whole of its end period), `POST /pipelines/{id}/runs/{run_id}/deliver`,
`POST /pipelines/{id}/runs/{run_id}/redeliver`, `POST /pipelines/{id}/runs/{run_id}/retry`,
`POST /pipelines/{id}/runs/{run_id}/acknowledge`, and
`POST /pipelines/{id}/mode/{dry_run|live|paused}`. A pipeline read as JSON resolves what the page
shows: the datasets and feature collections it reads with the parameter each fills, its workflow,
its destination's settings as the plugin names them with the names looked up at the last
validation, what starts a run, and its latest run; `GET /pipelines/{id}/runs` lists them all.
Starting or retrying a run answers `202` with the run in the `Location` header: poll
`GET /pipelines/{id}/runs/{run_id}` until its `status` is final, and follow its `links` to the
workflow job and the delivery report. The API reference lists the statuses.

## Derived dataset publications

How an openEO job that publishes a managed dataset survives a restart or an error (what it
publishes is in
[Dataset-update automation](dataset-updates.md#updates-from-derived-datasets)).

The job records its intent before writing, marks the publication `committing` at the
cancellation gate just before the commit, and writes the outcome and event together after
registration. A restart that finds it `committing` searches the store history above the
attempt's starting snapshot for the commit message naming the job and attempt: found, it
completes the publication with that snapshot; not found, nothing was published and the job runs
again, whoever submitted it. A job that recorded its event but stopped before finishing is
finished at restart and its event dispatched; one that finished but stopped before dispatching
is found by startup replay. Cancellation before the gate publishes nothing; after it, and while
a commit is unresolved, cancellation is refused.

An ordinary error after the gate (registering the artifact, publishing it, recording the
outcome) never loses a commit that landed. The failing attempt completes the publication if it
can, and the job finishes. If it cannot, the publication stays `committing`: a retry completes
it from the existing commit rather than computing and committing again. Startup recovery keeps
watching a pending final attempt while its dataset lock or another transient dependency is
unavailable; once completion succeeds, the job is marked finished and its one event is emitted.

## Automation jobs: retries and restarts

A pipeline run and a derived dataset refresh each run as an openEO batch job, visible under
`GET /jobs` and sharing the job pool with jobs submitted directly; there is no separate
automation queue or concurrency limit. Each job's id is derived from the event it answers and
its owner, so replaying an event at startup finds the existing job instead of creating another.
If Open Geo Service stopped after creating a job but before queueing it, startup queues that
existing job.

Such a job runs up to 3 times, the first attempt included, under the same job id.

- **A failure while the workflow runs is retried after a backoff** of 1, 2, then 4 minutes.
  This covers an unreachable source, a timeout, a server error, a store another writer is
  busy with, and also errors such as a truncated remote response, which look like invalid
  input but may not repeat. While it waits the job is `queued`, holding no worker, and no
  process runs it before its backoff has passed. An invalid argument discovered only while
  the graph runs may therefore use the full attempt budget; only graph validation and known
  save-result configuration errors can be classified as permanent before execution.
- **A permanent error is not retried**, because it fails the same way on every attempt: an
  invalid process graph, a request a process refuses (an unknown collection, for example),
  or invalid configuration found while saving the result, such as an unknown export or a
  units mismatch.
- **A restart during an attempt** requeues the job if it has attempts left. The interruption
  counts as an attempt, so a job that keeps crashing the server still stops.
- **A job still backing off at shutdown** waits out the rest of its backoff after the next
  start.
- **Cancelling during a backoff** takes effect at once, and the attempt history records it.
  Re-running a cancelled job with `POST /jobs/{job_id}/results` runs it; the earlier
  cancellation does not carry over.

When the attempts run out, the job stays `error`. Its error names the attempt, for example
`OSError: connection reset (attempt 3 of 3)`, and `GET /jobs/{job_id}/results` answers with it.
The job's `logs` field, and `GET /jobs/{job_id}/logs`, list every attempt with its time and
outcome. Re-running a failed job with `POST /jobs/{job_id}/results` starts a fresh attempt
budget.

Jobs submitted directly run once. A job still running in another Open Geo Service process, for
example one that has not finished shutting down, is not marked failed at startup: it is left to
that process, and taken over if the process exits without finishing it.
