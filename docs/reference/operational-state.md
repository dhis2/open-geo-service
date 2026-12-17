# Operational state (SQLite)

Open Geo Service keeps all its operational state in one SQLite database,
`<data_dir>/state.sqlite3`: dataset records, access policies, jobs, openEO jobs, pipelines,
stored process graphs, schedules and their results, and delivery reservations. A write changes
only the rows it touches, and a change that spans two kinds of state, such as a delivery
reservation and its job, is one transaction. This page describes the design, what it must keep
true, and how an instance with the earlier JSON files moves to it.

## Why

Each store used to be one JSON file. Every read parsed the whole file, and every write rewrote it
under a lock file. That had four costs:

1. **Writes grew with history.** A job's progress report rewrote every job in `jobs/jobs.json`,
   and job history is never pruned.
2. **Reads parsed everything.** Looking up one dataset parsed every record, and the store routes
   stayed fast only through a cache.
3. **No change could span two stores.** An export delivery reserved a job id in one file and
   created the job in another, so it needed recovery code for a crash in between. Deleting a
   schedule left its last result behind in another file.
4. **Queries were written by hand:** jobs by owner or status, and the newest published record of
   a dataset.

The files were small on a development instance, 15 to 64 KB, but grew with months of history on a
hosted one.

## Goals

- A job's progress write costs the same with 10 jobs as with 1,000.
- Looking up a dataset is an indexed query.
- A delivery reservation and its job, and a schedule and its last result, are each written in one
  transaction, and so are a table delivery's rows and the periods its update event names.
- A reader (`role: reader`) on the same machine keeps reading while the writer writes.
- An existing instance upgrades without downloading data, and keeps its dataset ids, URLs, jobs
  and reader policies.

Out of scope:

- a database shared across machines;
- keeping the catalog's rebuild state across a restart;
- job-to-dataset relations;
- backups beyond a snapshot of the writer's volume, SQLite's backup, or copying `data_dir` with
  every server stopped.

## Design

All operational state is in the database, whether the service writes it or people write it
through the API or the web interface. Files remain for data, configuration, locks and working
space.

### Tables

Each row keeps the record as its Pydantic model stores it, so the same model goes in and
comes out. The columns a query needs are copied out of the record in the same write. Their
timestamps are UTC at a fixed precision, so they sort as text.

| Table | Key | Indexed | Replaces |
| --- | --- | --- | --- |
| `records` | `artifact_id` | `dataset_id`, `seq` (tie-breaker), `published`, `created_at` | `artifacts/records.json` |
| `dataset_access` | `dataset_id` | | `artifacts/access.json` |
| `jobs` | `job_id` | `seq`, `status`, `created_at` | `jobs/jobs.json` |
| `openeo_jobs` | `job_id` | `seq`, `owner`, `status`, `created_at` | `openeo_jobs/jobs.json` |
| `pipelines` | pipeline id | | `pipelines/<id>.json` |
| `process_graphs` | process graph id | `seq`, `owner` | `process_graphs/process_graphs.json` |
| `schedules` | `dataset_id` | | `schedules.json` |
| `schedule_results` | `dataset_id`, referencing `schedules` | | `schedule_results.json`, its results |
| `schedule_clock` | one row | | `schedule_results.json`, its heartbeat |
| `notification_state` | one row | | `notifications.json` |
| `delivery_reservations` | idempotency key | `delivery_job_id`, unique | `exports/delivery_reservations.json` |
| `gc_pending` | `dataset_id` | | `gc-pending/<id>` |
| `state_meta` | name | | nothing: the import's receipt (when) |
| `dataset_deletions` | `dataset_id` | | nothing: new |

- Nested state stays inside its record: a job's events and checkpoints, and a
  pipeline's runs, validation and checkpoint. A pipeline keeps only its newest runs.
- `dataset_access` is independent of the artifact rows, so a dataset can be restricted before its
  first ingestion and keeps its policy when its artifacts are recreated (see
  [Private data](../security/restricting-data-access.md#private-data)).
- `seq` keeps the order the files listed their entries in, which listings show. SQLite's own row
  ids cannot carry it, as a `VACUUM` may renumber them.
- A schedule's last result is keyed by its dataset and references the schedule, so deleting the
  schedule deletes its result in the same statement (`PRAGMA foreign_keys=ON` on every
  connection). The import leaves out results whose schedule is already gone.
- A delivery reservation names one job, which it references, and no two name the same one. The
  import leaves out a reservation whose job was never created.
- `gc_pending` holds the time from which a raster store's unreachable data may be collected. It
  is written after the rollback or replacement that left the data, under the store's write lock.
- `dataset_deletions` marks a dataset whose delete has removed its records but maybe not yet its
  files. It is written in the transaction that removes the records and cleared once the files are
  gone; the writer finishes any marked delete at startup, and no record of a marked id is written.
- Pipelines, process graphs and schedules are more than definitions. The runner writes a
  pipeline's runs and automation state. Any signed-in person stores process graphs, and every
  openEO execution reads them. A schedule belongs with its results, and is set up through the
  `/schedules/sync` API or the web interface.

### What stays as files

| Kind | What | Where |
| --- | --- | --- |
| Data | Datasets and their STAC catalog | `catalog/`, on disk or in a bucket |
| Data | Job result files and export manifests | `jobs/<id>/results/` |
| Configuration | `geoservice.yaml`, `.env`, plugins, dataset templates | outside `data_dir` |
| Locks | The writer lease, and one lock per derived dataset and per active delivery | `writer.lock`, `writer.json`, `derivations/`, `exports/active/` |
| Working space | Files being written, and cached source downloads | `tmp/`, `cache/` |

Job results stay files because they are bulk data, from megabytes to gigabytes. In SQLite, a
large result would hold the writer's transaction for its whole write, and serving a
`result.zarr` would take a blob query per chunk.

### Writer and readers

There is one writer. It opens the database read-write, creates the schema, and checks
the writer lease before each write. A write is one short `BEGIN IMMEDIATE` transaction, with no
network or compute work inside it, on connections with `synchronous=FULL` and a busy timeout.

The code uses Python's `sqlite3` and no ORM. Each store's SQL stays in its module. The
connection settings and the numbered schema steps, tracked in `PRAGMA user_version`, live in one
shared module.

The database runs in WAL mode, so readers keep reading during a commit. The writer creates the
database and its `-wal` and `-shm` files. A reader opens it with `mode=ro` and creates
no tables or state. It may create those two files if they are missing. If it cannot, for example
on a read-only mount while the writer is stopped, it fails readiness and says why. The database
is never opened over NFS or EFS, where SQLite's locking is unreliable.

### On a cloud instance

With `catalog/` in a bucket, the database stays in `data_dir` on the writer's persistent block
volume (EBS, or a Kubernetes persistent volume with one replica), never in the bucket. On EC2
that is an EBS volume holding all of `data_dir`, not the instance store, which is lost when the
instance stops. Readers on other machines have no database to read, so the
writer serves every read itself. Reads therefore use their own connections, not the writer's, so
a request is not held behind a job's write.

The writer's volume is backed up with snapshots (see the
[instance guide](../setup/instance-guide.md)). A block snapshot is safe while the writer runs: it captures
the database and its `-wal` file at one instant, and SQLite recovers it as after a power cut. A
file copy of a live database is not, so use SQLite's backup, or copy `data_dir` with its `-wal`
file only once every server on it has stopped, the read-only ones too: a committed change can
stay in the `-wal` file until the last connection closes
([Data folder layout](data-folder-layout.md#the-state-database)).

## What must not change

These are the behaviours a rewrite of the stores is most likely to break. Each gets a test
through the routes and services, not through the store functions.

1. A raster's Icechunk `main` moves before its record, and startup reconciles the two.
2. A vector or table file is written before its record, and a replaced file stays for a minute.
3. Every record write rewrites the catalog before it returns, outside the SQL transaction.
4. The newest published record can differ from the newest record, and ties go by `seq`.
5. openEO job fields that HTTP responses leave out are still stored: the publication intent, the
   cancellation gate, the commit marker and the retry times.
6. Create refuses a duplicate id, upsert replaces, and mutate raises for an unknown id. A
   replaced process graph keeps its owner, and a pipeline edit names the revision it read.
   Artifact paths are imported as stored.
7. A job's outcome and its events commit together and are dispatched after the commit. Event ids
   and replay order do not change.
8. Dataset access follows [Private data](../security/restricting-data-access.md#private-data):
    - protected reads return `401` or `403`;
    - jobs and held results are checked against the current policies;
    - the instance does not start without authentication while any dataset is restricted.

## Moving an existing instance

An instance that still keeps its state in JSON files moves to the database on its first start. Stop the old server, and copy `data_dir` if you want a way back.

On its first start, the new writer first moves a data folder from before `catalog/` into it
(`migrate_on_start`), as the import reads the paths that move rewrites. It then imports all eleven stores in one transaction, before it serves requests or recovers jobs. A file that fails validation stops startup and names the file.
An absent file is an empty store. The same transaction sets `PRAGMA user_version` to 1, and
records when the import ran.

The imported files are then renamed `<name>.imported`, and the writer writes `state.initialized`
beside the database, as it also does when it creates one for a new instance. That marker says the
instance has a database, so keep it.

At each start, the writer checks these rows in order:

| `state.sqlite3` | `state.initialized` | Old files | The writer |
| --- | --- | --- | --- |
| older version | any | any | upgrades it, then opens it |
| this release's version | any | any | opens it and never imports again |
| newer version | any | any | refuses to start: a newer release wrote it, and its version is left as it is |
| missing, or version 0 | present | any | refuses to start: restore the database, or roll back. Remove the marker only to start again with no state |
| missing, or version 0 | absent | present | imports them. Version 0 is an import that was interrupted and rolled back |
| missing | absent | absent | creates an empty database |

A reader reads only a database at this release's version, and fails readiness
(`GET /ready`, `503` with the reason) otherwise, or while it finds restrictions with no token or
OIDC provider configured. `GET /health` stays a liveness check.

Rolling back depends on whether the new writer has written anything since the move:

- **Before its first write:** run the previous release, rename the files back, and remove
  `state.sqlite3` and `state.initialized`, so a later start of the new release imports again. With
  a bucket, also delete `writer.json` under its prefix, then start the previous release once with
  `GEOSERVICE_TAKE_OVER_WRITER_LEASE=1`: the new writer released the lease with its SQLite digest,
  which the previous release cannot match, and a catalog with no lease needs the setting.
- **After it:** with `catalog/` on disk, restore the copy of `data_dir`, which loses everything
  written since. With a bucket, the bucket has moved on, including mutable Icechunk metadata, so
  fix forward instead.


## Bucket writer lease

With `catalog/` in a bucket, the writer lease hands the next writer a digest of the records
([One writer per instance](../setup/instance-guide.md)). A known mismatch refuses startup, even when
takeover is asked.

The digest comes from one SQLite snapshot, as canonical JSON: the records in `seq` order, then
the access policies in dataset id order. The policies are included because a writer with
different policies would publish the catalog without their restriction marks, so a policy change
alone changes the digest.

The JSON store's lease named the SHA-256 of `artifacts/records.json`, which no database's digest
matches. The import does not carry it over: no instance ran on a bucket before the database, so
the first start on a bucket after the upgrade is a documented step instead (instance guide,
"Moving an instance to a new release"): delete `writer.json` under the prefix, then start once
with the takeover setting. `migrate_layout`, and the move at the writer's start, take only the
data folder's lock, not the bucket's lease: an instance from before `catalog/` was never on a
bucket.

On `docker stop` or a Kubernetes pod stop (SIGTERM), the writer refuses new writes, waits up to
5 s for its bucket writes in flight, then releases the lease. If they have not finished, it
leaves the lease unreleased, and the next start needs the takeover setting. It closes the
database only after the release. A writer started on an empty volume, such as a pod whose volume
was not mounted, creates an empty database; the lease refuses it, because its digest differs from
the released one, and the catalog is left alone.

This covers a clean stop only. A writer that crashed or was killed released nothing, so its
next start needs the takeover setting.

## How it was measured

- A job's progress write takes 1.05 ms with 10, 1,000 and 10,000 jobs, against 11, 49 and 487 ms
  on the JSON files.
- One dataset's detail reads only its rows: 1.6 ms with 301 records, against 46 to 69 ms reading
  them all. A store route request for a dataset with 301 records takes 2.6 to 2.8 ms, reading and
  decoding the newest published record only, against 2.2 to 2.4 ms through the cache it replaced.
- Ingest, sync, a batch job, a pipeline run and a restart were run locally and on a bucket with
  the hosted S3 tests. On a bucket, a writer stopped with SIGTERM restarts on its volume without
  the takeover setting, no bucket write lands after its release, a writer on an empty volume is
  refused, and a volume snapshot taken during a write restores with the instance guide's steps.

## Alternatives considered

| Choice | Turned down | Chosen | Why |
| --- | --- | --- | --- |
| Scope | Three stores first, the rest later | All eleven in one release | Three stores keep a delivery reservation and its job apart, and leave a second migration to come. |
| Journal | Rollback journal (`DELETE` mode), so readers need no WAL files | WAL on a local volume | In `DELETE` mode, a commit blocks readers, and a crashed writer's hot journal blocks a reader. |
| Migration | An offline command with a dry run, a cutover marker, a SQLite backup and S3 version inventories | Import on first start, with `user_version` as the receipt | There is no backward-compatibility promise, the stores are small, and a copy of `data_dir` gives the same way back. |

## Open follow-ups

- A write killed part way has not yet been shown to leave the previous state readable on Windows.
- Listing datasets: with 301 records it takes 0.1 to 0.2 s, about 80% of it looking up each
  dataset's template (`registry_datasets.get_dataset`), not reading records.
- Job history is never pruned. A progress write no longer grows with it, so pruning is about the
  database's size, not write cost.
