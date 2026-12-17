# Data folder layout

Everything an instance stores lives in its data folder, the `data_dir` set in `geoservice.yaml`.
The datasets sit in `catalog/`, one folder per dataset, laid out as a
[Portolan](https://spec.portolan-sdi.org/) catalog. GeoService's own state sits beside it.

```
data/
  catalog/                       the datasets, and the STAC catalog describing them
    catalog.json  README.md  AGENTS.md
    rasters/                     a sub-catalog, while one of its datasets is published
      catalog.json  README.md  AGENTS.md
      <id>/                      from the dataset's first write
        collection.json  README.md  AGENTS.md
                                 once the dataset is published
        data.icechunk/           the Icechunk store: `repo`, which each commit replaces, and
                                 snapshots/ manifests/ chunks/ transactions/, written once
        thumbnail.png
    vectors/
      catalog.json  README.md  AGENTS.md
      <id>/
        collection.json  README.md  AGENTS.md
        <id>.<uuid>.parquet      the current GeoParquet file; a replaced one stays a minute
        <id>.<uuid>.pmtiles      the vector tiles of each
        styles/default.json      its MapLibre style, with GEOSERVICE_BASE_URL set
        thumbnail.png
    tables/
      catalog.json  README.md  AGENTS.md
      <id>/
        collection.json  README.md  AGENTS.md
        <stamp>-<uuid>.parquet   the current Parquet file; a replaced one stays a minute
    profiles/
      catalog.json  README.md  AGENTS.md
      <id>/
        collection.json  README.md  AGENTS.md
                                 the profile, with its current definition's files as assets
        <digest>/                its files built from one definition, named by its digest
          <collection>.parquet   its values for every feature of a collection, rebuilt from
                                 table datasets
  state.sqlite3                  the state database: the dataset records, which name each
                                 dataset's current files, the restricted datasets' readers,
                                 jobs, schedules, pipelines and the rest of GeoService's state
  state.sqlite3-wal  -shm        its write-ahead log, while a process has it open
  state.initialized              says the instance has a database: keep it (see below)
  tmp/                           files being written
  cache/                         source downloads kept for reuse
  jobs/  openeo_jobs/            job results, and the leases of running jobs
  derivations/  exports/         locks of derived datasets and of deliveries in progress
  writer.lock  writer.json       the writer lease
```

## Rules

- **A dataset has one folder, named by its id**, from its first write, published or not.
  Publishing changes the record, not the files. A dataset id starts with a lowercase letter and
  holds only lowercase letters, digits, `_` and `-`, at most 128 characters.
- **Nothing GeoService keeps for itself lives under `catalog/`**: no locks, markers or
  half-written files. A file is written in `tmp/` and moved into place, so a reader of
  `catalog/` never sees a partial file.
- **Every file is written through one object interface** (the `storage` package), flushed to disk before
  the write returns. At its start the writer removes the vector and table files a write stopped
  before their record left behind, in a folder whose dataset has a record; a folder no record
  names is left alone, as when `catalog/` is restored before the state database.
- **A folder of `catalog/` may be a mount of its own.** A file moved there from `tmp/` on
  another filesystem is copied beside its target first, so the last step is still a rename
  within one filesystem and a reader sees the old file or the new one.
- **A new version of a vector or table dataset is a new file.** The record names the current
  one and lists the files it replaced, with when. A replaced file is removed by a write a
  minute or more later, so a reader that has just read the record can still open the file it
  named. No file time is read, as object storage cannot set one.
- **The records decide what is listed and served.** The listings and the catalog read the
  records, never the folder, and `/stac` serves no file in the folder of a dataset not
  published (see below).

## The storage package

`open_geo_service/storage/` is the one way into the data folder. It holds the layout
(`layout.py`, every path to a dataset file), the local and S3 backends (`local.py`, `s3.py`), the
Icechunk repositories (`icechunk.py`), the writer lease (`writer_lease.py`, with `s3_lease.py` in
a bucket), and the write locks, expiry and garbage collection of raster stores (`retention.py`).
Only the package opens a repository or an object store: `make lint` checks it with the
import-linter contract in `pyproject.toml`. The two exceptions touch no data folder: the CHIRPS3
plugin reads its source's own Icechunk repository, and the Python client opens a published
dataset over HTTP.

`data_dir` is the one folder setting. It holds the writer's state and, with the local backend,
`catalog/` too, so a laptop or server has one folder to move and back up. With the S3 backend
`catalog/` is in the bucket and prefix the `storage` block names, and the state stays in
`data_dir` on the writer's disk. Only the package works out where `catalog/` is.

## In an S3 bucket

`catalog/` can be in an S3-compatible bucket instead of the data folder, set with a `storage`
block in `geoservice.yaml`. Only `catalog/` moves: the state database, `tmp/` and the
download cache stay in `data_dir` on the writer's disk, so `data_dir` is still required. The
database is never in the bucket, nor on a network file system (NFS, EFS), where SQLite's locking
is unreliable.
Without the block, `catalog/` is in `data_dir` as above.

```yaml
storage:
  backend: s3
  bucket: geoservice
  prefix: sierra-leone          # optional: catalog/ is then <bucket>/<prefix>/catalog/
  endpoint: https://s3.example.org   # optional; AWS S3 without it
  region: eu-west-1
  access_key_id: ${S3_ACCESS_KEY_ID}       # optional; without both, the AWS_* environment
  secret_access_key: ${S3_SECRET_ACCESS_KEY}   # variables or the machine's role
  connect_timeout_seconds: 5    # the defaults
  timeout_seconds: 30
  retries: 3
  public_reads: false           # true: anyone reads what is published from the bucket
  # public_url: https://geoservice.s3.eu-west-1.amazonaws.com/sierra-leone/catalog
                                # optional, with public_reads: where clients read catalog/ from
  # read_role: arn:aws:iam::123456789012:role/geoservice-read
                                # optional: readers of what needs sign-in read it from the bucket
  # read_endpoint: https://s3.example.org
                                # optional, with read_role and endpoint: where readers reach it
```

The layout in the bucket is the same as on disk. Data files, derived files and Icechunk stores
are written and read through the same storage package, with the same timeouts and retries for
every client, so an unreachable bucket fails a write within seconds. A file written in `tmp/`
is uploaded, in parts when it is large, and appears in the bucket only whole. A create-only
write is decided by the bucket's conditional write, which the server has to support: RustFS,
which the tests run against, does. GeoService still serves `/stac` and the file downloads from
the bucket.

Each file GeoService writes is stored with the `Content-Type` and `Cache-Control` that `/stac`
sends for it, so a client reading the bucket directly gets the same. The headers are set when an
object is written: an object already in the bucket keeps the ones it was written with until it
is replaced, and data files are never rewritten. Icechunk writes its own
objects without them: a CDN in front of the bucket should mark an Icechunk store's `chunks/`,
`manifests/`, `snapshots/` and `transactions/` immutable and revalidate the rest (the instance
guide's "A CDN in front" has the setup, and CORS for browsers).

With `public_reads: true`, anyone can read the catalog's own documents and the folder of every
published dataset straight from the bucket, without GeoService. The writer keeps one statement
in the bucket policy that allows it, rewritten with the catalog, so it follows every publication
and every change to a dataset's readers. A restricted dataset, a dataset not yet published, the
writer's lease and everything outside `catalog/` stay private, and nothing is public while every
read needs sign-in. As the bucket takes no sign-in, the catalog's links to a restricted dataset
name it on GeoService, at `GEOSERVICE_BASE_URL`; without that setting they stay relative, and a
client reading from the bucket cannot follow them. A policy the bucket refuses is not left as it was: the statement is removed,
so the bucket is read through GeoService until a write succeeds. The setup is in
[Run on an S3 bucket](../setup/s3-bucket.md#public-reads).

With `public_url` as well, the address clients read `catalog/` from (the bucket's, or a CDN's in
front of it), the API sends them there for those datasets: the `stac` link of `/datasets`, and the
data, tiles, style and thumbnail of `/collections/{id}`, which the map viewer reads. A file's
address is `public_url` followed by its path in `catalog/`, so the relative links of a document
read from there stay in the bucket. A feature collection's style in the catalog names its tiles
there too. The API sends clients to the bucket for a dataset only once the catalog's documents
for it are there. After the bucket refuses the policy, the API and the styles point at GeoService
until a write is in force again.

With `read_role`, readers of a dataset that needs sign-in can read it straight from the bucket
too, restricted datasets included. GeoService decides who may read when a reader asks for a
credential (`GET /datasets/{id}/credentials`), with the check every read of the dataset gets; the
bucket enforces it on every read. The credential reads the dataset's folder,
`catalog/{kind}/{id}/`, and nothing else, for 30 minutes: the writer assumes the role with STS and
narrows the session to that folder, which AWS, MinIO and RustFS support alike. Such a dataset's
collection links to the credential (`rel: credentials`, written only with `GEOSERVICE_BASE_URL`)
and names each file's address in the bucket as the asset's `alternate.s3`, with where the bucket
is in `storage:schemes`. How a reader uses it is in
[Run on an S3 bucket](../setup/s3-bucket.md#reads-of-what-needs-sign-in). GeoService's own
clients, the Python client and the map viewer, still read such a dataset through GeoService.

Two costs come with it. Revoking a reader takes effect when their credential expires, up to 30
minutes later. And a reader's credential reads the whole folder, so a raster's unpublished commits
on its write branch too, which `/stac` serves as well.

One writer per bucket holds across machines: the writer also holds a lease object,
`writer.json` beside `catalog/` under the prefix (see [One writer per
instance](../setup/instance-guide.md#one-writer-per-instance)). `migrate_layout` moves a local data folder only. The tests run against RustFS in
Docker when Docker is running, and are skipped otherwise.

## Records and the catalog

The dataset records decide what GeoService advertises. The STAC catalog in `catalog/` is a view
of them that can be rebuilt from them at any time. The records are rows of the state database
(`ingestions/records.py`), separate from the file storage interface, and stay on the instance's
disk when the datasets move to object storage. Code reads them through `ingestions/services.py`.

- **For an Icechunk raster, `main` moves first and the record follows.** Publishing, a sync of a
  published store and a rollback move `main`, then write the record. After a crash between the
  two, `main` wins: the writer brings the record into step with it at startup. A records
  backend keeps this order.
- **The catalog follows the records.** Every records write rewrites the catalog before it
  returns. If the rewrite fails, the records stay written and the catalog lags them: the
  writer retries every minute, with or without the scheduler, and removes no replaced vector or
  table file until a rewrite succeeds, so every file the catalog links stays.

## The state database

`state.sqlite3` holds everything GeoService keeps about the datasets and its own work: the dataset
records and restrictions, native and openEO jobs, stored process graphs, pipelines, schedules and
their last results, the notification queue, delivery reservations, and the stores due for
collection. Each store is a table, and each write one short transaction, so a write killed part
way leaves the previous state. The design is in
[SQLite for operational state](operational-state.md).

- **The writer creates it** when it takes the writer lease, and writes `state.initialized` beside
  it. A reader only reads it, and answers `503` until the writer has created it, on
  `GET /ready` too, which the container's health check reads; `GET /health` answers whenever the
  process does.
- **Keep `state.initialized`.** With the marker present and the database missing, the writer
  refuses to start rather than begin with no state: restore the database from a backup. Remove
  the marker only to start again with no state on purpose.
- **An instance from before the database is moved on the writer's first start.** It imports the
  JSON files the state was kept in before (`artifacts/records.json`, `jobs/jobs.json`,
  `schedules.json` and the rest) in one transaction, and renames each `<name>.imported`. A file
  it cannot read stops startup, names the file, and imports nothing. It first moves the data
  folder into this layout ([below](#moving-an-instance-to-this-layout)).
- **Back it up with the volume** (a block snapshot is safe while servers run), or with SQLite's
  backup, which is safe while any server has the database open:
  `python -c "import sqlite3; sqlite3.connect('state.sqlite3').backup(sqlite3.connect('copy.sqlite3'))"`,
  or `sqlite3 state.sqlite3 ".backup copy.sqlite3"` where the `sqlite3` tool is installed. A
  committed change can still be only in `state.sqlite3-wal`: SQLite moves it into the database
  when the last process with it open closes it, and a reader keeps it open after the
  writer stops. So copy the data folder as files only with every server on it stopped, the
  readers too, and with the `-wal` file. `state.sqlite3` alone holds everything only when
  no `-wal` file is beside it, or it is empty. [Backups](../setup/s3-bucket.md#backups) has the rest.

## The catalog

The writer keeps a STAC catalog of the published datasets in `catalog/`, in the shape of a
Portolan catalog: the root `catalog.json`, a sub-catalog per kind of dataset and one of profiles,
and a `collection.json` beside each dataset's or profile's data, each with a `README.md` and an
`AGENTS.md`. It
rewrites them whenever a record changes, before the write returns, and all of them when it
starts, which picks up an upgrade, a changed template or a changed public address. A reader
writes none of it, so after an upgrade the writer starts first.

- **Only what is published is listed.** A dataset written but not yet published has its folder
  and data, but no `collection.json`, and no catalog links to it.
- **Every link stays inside `catalog/`.** Links between documents are relative, and so are the
  data assets: the Icechunk store, the GeoParquet and PMTiles files, the Parquet file, the
  thumbnail, so the catalog can be read from any host without GeoService.
- **What needs the public address is written only with it.** The host provider's address is
  written only when `GEOSERVICE_BASE_URL` is set. So is a feature collection's MapLibre style, a file in its
  `styles/` folder that its `style` asset links: MapLibre resolves the tiles URL in a style
  against the page rather than the style, so the style names its PMTiles file by absolute URL.
  Portolan asks for the host's address and for a style beside PMTiles, so a catalog meant to be
  published needs the setting.

`catalog/` is the instance's live working tree, not a published copy. Beside the published
datasets it holds those written but not yet published, such as an openEO result saved with
`publish: false`, and every Icechunk store's write branch, which holds what a sync has written
before it is published. `/stac` serves `catalog/` as a static host of it would, with one
difference: it answers 404 for every file in the folder of a dataset that is not published, an
unpublished store included. A `collection.json` in the folder says it is published; without one
the records decide, so a dataset the catalog could not describe is still served where openEO
lists it, and its `collection.json` answers 503 with `Retry-After` until the catalog describes
it. The writer tries such a dataset again after a minute, then waits twice as long after each
failure, up to an hour, and `Retry-After` gives the wait. A published store is served whole, its
write branch included, as Icechunk readers open the repository rather than one branch.

So do not serve `catalog/` itself from a static host or a public bucket: it would serve the
unpublished datasets too, and a restricted dataset's files, which `/stac` serves only to its
readers. A public copy needs an export of the published datasets, which GeoService does not have
yet. The documents of an instance that requires sign-in also name its
sign-in schemes (`auth:schemes`), which a copy hosted elsewhere would advertise. openEO's
`/collections` are still built on request, from the same builders, with absolute links. Their
assets name the same files: in the bucket (`public_url`) once the catalog's documents for the
dataset are there, and under `/stac` before, which serves a published dataset's files whether or
not the catalog describes it.

## Icechunk format version

Raster stores are written in Icechunk spec major version 2 (spec 2.1 with Icechunk 2.1 and later),
and the `icechunk>=2.3.1,<3` bound in `pyproject.toml` is what keeps them there. Icechunk's
[version policy](https://icechunk.io/en/latest/reference/version-policy/) ties each library's
major version to the spec's major version, the one byte recorded in every metadata file's header:

- Within a major version, minor spec versions are compatible both ways: any 2.x library reads
  and writes any spec 2.y repository, ignoring features of a newer minor version it does not know.
- A library of major version N reads and writes spec major versions N and N-1, and reads older
  ones on a best-effort basis. Icechunk 3.x will still read and write today's stores; Icechunk 1.x
  cannot read them.
- A new major version may need a migration, which rewrites metadata only
  (`icechunk.upgrade_icechunk_repository` from 1 to 2). The previous major version gets bug and
  security fixes for at least a year.

So raising the bound to a new major version is a deliberate change. It writes a format that
readers on the previous major version cannot open: first check that every reader of an
instance's stores opens it (icechunk-js in the map viewer and DHIS2 Maps, GDAL's Icechunk driver,
the QGIS Datacube Viewer), and say in the release notes which of them it leaves behind.

## Moving an instance to this layout

An instance written by an earlier version keeps its datasets in `rasters/`, `vectors/`,
`tables/` and `thumbnails/` at the top of the data folder, and its raster stores without the
`ingest` write branch: their `main` is the newest write, not the published version. The writer
moves them when it starts (`migrate_on_start` in `migrate_layout.py`), before it imports its state,
and nothing is downloaded again; a reader reads none of those stores until then. See
[Moving an instance to a new release](../setup/instance-guide.md#moving-an-instance-to-a-new-release).
