# Instance guide

This page is for whoever sets up and runs an Open Geo Service instance for a country, a region or
an organisation.

An **instance** is a folder with the configuration and plugins for one context. It installs
open-geo-service as a dependency with a pinned version, so you upgrade when you choose, and your
configuration stays separate from the service's code.

!!! warning "Before you ingest real data"
    An open local trial is fine for public sample data. Before others use an instance, decide who
    may read, publish and run jobs, and turn on [authentication](../security/authentication.md).
    Who may read a dataset can change later: a [restriction](../security/restricting-data-access.md)
    applies to every version of the dataset. Who owns a saved workflow or a batch job is recorded
    when it is created: those created while authentication is off have no owner and stay with
    operators.

---

## Set up an instance

Follow the [quick start](quick-start.md): it creates the folder, installs Open Geo Service, writes
the files with `geoservice init` and starts the instance. The folder then holds:

```
my-geoservice/
├── pyproject.toml          # declares open-geo-service as a dependency
├── uv.lock                 # locked dependency tree for reproducible installs
├── geoservice.yaml         # instance config: extent, data_dir, plugins_dir
├── .env                    # settings and data source keys; not for version control
├── .gitignore
├── plugins/                # your own data sources, processes and workflows
└── data/                   # downloaded data and the instance's state
```

To set it up like another instance, with the same datasets, schedules and pipelines, apply that
instance's manifest — see [Copy an instance's setup](copy-an-instance.md).

### Keep it in a git repository

An instance does not have to be a git repository. Make it one to track changes to its configuration
and plugins, share them, or set up the same instance in several places:

```bash
git init
git add .
git commit -m "Set up the instance"
```

`geoservice init` wrote a `.gitignore` that leaves out `.env`, which holds your keys, and `data/`.
Commit `uv.lock`, so that everyone working with the repository installs exactly the same versions.

### Run unreleased code

To track the latest unreleased code instead of a release, point open-geo-service at git in
`pyproject.toml`, and remove the version from the dependency (`open-geo-service[server,dhis2]`):

```toml
[tool.uv.sources]
open-geo-service = { git = "https://github.com/dhis2/open-geo-service.git", branch = "main" }
```

Installed this way, it has no web interface or openEO editor: only releases and the Docker image
include their builds. Add no `override-dependencies` to `pyproject.toml`: an override replaces the
requirement it names, so a copied bound can loosen what Open Geo Service itself requires.

## Configuration

`geoservice.yaml` describes the instance:

```yaml
id: sierra-leone-geo-service       # unique identifier for this instance
name: Sierra Leone Geo Service     # display name shown in the web UI

extent:
  name: Sierra Leone
  bbox: [-13.5, 6.9, -10.1, 10.0]   # [xmin, ymin, xmax, ymax] in WGS84
  country_code: SLE                   # ISO 3166-1 alpha-3, required by some plugins

data_dir: ./data
plugins_dir: ./plugins/
```

| Field | Required | Description |
| ----- | -------- | ----------- |
| `id` | No | Unique instance identifier used as the STAC catalog id. Lowercase, hyphen-separated (e.g. `sierra-leone-geoservice`). Defaults to `open-geo-service` |
| `name` | No | Display name shown in the web UI. Defaults to `Open Geo Service` |
| `extent.bbox` | Yes | Bounding box in WGS84 decimal degrees |
| `extent.name` | No | Human-readable label shown in API responses |
| `extent.country_code` | No | ISO 3166-1 alpha-3 — required by some plugins |
| `data_dir` | Yes | Directory for downloaded files and Zarr stores, resolved relative to the config file |
| `storage` | No | Where `catalog/` is: in `data_dir` without it, or in an S3-compatible bucket with `backend: s3` — see [In an S3 bucket](../reference/data-folder-layout.md#in-an-s3-bucket) and [Run on an S3 bucket](s3-bucket.md). The rest of `data_dir` stays on the local disk |
| `crs` | No | The CRS that thumbnails of feature collections and tables are drawn in. Datasets are always stored in their own CRS. Defaults to `EPSG:4326` |
| `plugins_dir` | No | Directory containing `rasters/`, `vectors/`, `processes/` and `workflows/` plugin subdirectories |
| `snapshot_retention_days` | No | How long a raster store keeps the versions it replaced, for rollback and for readers still on them. One snapshot per sync; about 1.8 MB a day for an appending daily store, so tens of MB per dataset at the default. `0` keeps only the current version. Defaults to `30` |
| `role` | No | `writer`, the default, or `reader` for a second server on the data folder another process writes — see [A reader beside the writer](#a-reader-beside-the-writer) |
| `app` | No | Set `false` to run without the web app at `/app/` — see [Running without it](../reference/web-app.md#running-without-it). Defaults to `true` |
| `mcp` | No | Set `true` to serve the MCP endpoint at `/mcp`, for AI assistants — see [AI assistants (MCP)](../interfaces/mcp.md). Defaults to `false` |
| `publish_processes` | No | Set `false` to leave the openEO process out of a computed dataset's STAC collection, which then names only its inputs and the processes run. Anyone who can read the collection reads the process, shortened as [workflow automation](../automation/dataset-updates.md) describes. Defaults to `true`, so readers can see how a dataset was computed and repeat it |
| `scheduler` | No | Instance-level scheduled dataset-sync configuration. See [Scheduled dataset synchronization](../automation/scheduled-sync.md) |

To find the bounding box for a region, [bboxfinder.com](http://bboxfinder.com) is a useful tool.

`.env` holds the settings read when the server starts, such as the port and the
[compute limits](#compute-limits), and the keys of the data sources you ingest (see
[Data source credentials](credentials.md)). Keep it out of version control. A variable already set in
the environment takes precedence over `.env`.

The server reads `geoservice.yaml` from the folder it starts in. To keep it elsewhere, set
`GEOSERVICE_CONFIG` to its path. Restart the server after changing either file. For plugins, see
[When a change takes effect](../plugins/index.md#when-a-change-takes-effect).

---

## Adding plugins

Plugins extend the instance with custom raster and vector datasets, processes, and workflows. They live in `plugins_dir` and are loaded automatically. The `plugins_dir` is added to `sys.path`, so Python modules placed directly inside it are importable.

```
plugins/
├── rasters/
│   ├── enacts_rainfall.yaml    # raster dataset template
│   └── enacts.py               # streaming plugin class
├── vectors/
│   └── districts.yaml          # vector dataset template
├── processes/
│   └── spatial_stats.py        # @process-decorated functions
└── workflows/
    └── aggregate_for_dhis2.json
```

See [Plugins](../plugins/index.md) for the plugin types, and [Raster plugins](../plugins/rasters.md) for the dataset template field reference and streaming plugin contract.

---

## Upgrading and troubleshooting

### Upgrading

To move to a newer release, bump the pin in `pyproject.toml` (e.g. `open-geo-service[server,dhis2]==X.Y.Z`), then:

```bash
uv lock --upgrade-package open-geo-service
uv sync
```

Commit the updated `uv.lock` so everyone gets the same versions.

> **`uv sync` alone does not upgrade.** It only makes the environment match the lockfile. To actually move to a newer version you must re-lock first (`uv lock --upgrade-package open-geo-service`) — this is true both for a pinned release and for a git source.

If you track the latest unreleased code via a `[tool.uv.sources]` git entry, `uv lock --upgrade-package open-geo-service` re-resolves to the current branch head. To pin to a specific commit instead:

```toml
[tool.uv.sources]
open-geo-service = { git = "https://github.com/dhis2/open-geo-service.git", rev = "abc1234" }
```

Pinning to a released version (`==X.Y.Z`) is recommended over tracking `main`: a release is reproducible, whereas `main`'s dependency tree shifts over time and can change under you between syncs.

### Moving an instance to a new release

Upgrade and start the server; it moves the instance itself. An instance keeps its datasets in
`catalog/` ([data folder layout](../reference/data-folder-layout.md)) and Open Geo Service's state (records, jobs,
schedules, pipelines and the rest) in one database, `state.sqlite3`
([The state database](../reference/data-folder-layout.md#the-state-database)). On its first start, the writer
of an instance from before `catalog/`, `data.icechunk` and the state database takes the steps it
needs:

1. Moves each dataset from `rasters/`, `vectors/`, `tables/` and `thumbnails/` into its folder in
   `catalog/`, by renaming, and rewrites the paths that name it. Each raster store written before
   the `ingest` branch existed gets that branch, with `main` as its published version.
2. Imports the JSON files into the database and renames each `<name>.imported`, or upgrades the
   database it finds. Either way, the store paths recorded in it then name `data.icechunk`.
3. Renames each raster's Icechunk store from `<id>.icechunk` to `data.icechunk`.

The move downloads no dataset again, and existing API routes are unchanged. A client that opens a
raster through its STAC `icechunk` asset follows the new name; a saved link to an
`<id>.icechunk/` folder answers `404`. The log lists each
move. Start the writer before any reader: a reader serves only what the writer has moved, and
answers `503` until the database exists.

With `catalog/` in a bucket, the first start after the move to the state database takes one step
by hand: delete `writer.json` under the bucket's prefix, then start the writer once with
`GEOSERVICE_TAKE_OVER_WRITER_LEASE=1`. The lease names a digest of the JSON records, which the
database's never matches, and a catalog with no lease needs the setting. Later starts need neither.
Before that start, rename each raster store in the bucket from `rasters/<id>/<id>.icechunk/` to
`rasters/<id>/data.icechunk/`, as the writer renames only stores on disk (for example
`aws s3 mv --recursive s3://<bucket>/<prefix>/catalog/rasters/<id>/<id>.icechunk/ s3://<bucket>/<prefix>/catalog/rasters/<id>/data.icechunk/`).

It refuses to start, says why, and changes nothing, when:

- **A dataset's id breaks the id rule** (lowercase letters, digits, `_` and `-`, starting with a
  letter). It names each one: delete it, or ingest it again under a valid id.
- **`catalog/`, or a folder in it, is on another disk than the data folder.** Start it with
  `catalog/` on the same disk, then move `catalog/` or its folders.
- **The instance is on the layout before `rasters/` and `vectors/`** (`downloads/` or `features/`
  in the data folder, or `datasets/` in `plugins_dir`). Move it to the
  `rasters/` layout first with `python -m open_geo_service.migrate_layout` of an earlier release
  that still handles it.
- **A JSON file cannot be read.** It names the file. Put the file right and start it again.
- **A raster has both `<id>.icechunk` and `data.icechunk`.** It names both: keep one, then start
  it again.

If a raster store cannot be given its write branch, startup stops naming it; start again, and it
continues where it stopped.

To see the moves without making them, run
`uv run python -m open_geo_service.migrate_layout --dry-run` from the directory the instance's
`.env` is in. Without `--dry-run` it makes them, as the server would.

To keep a way back, copy the data folder before the first start. Going back to the previous
release means restoring that copy, which loses everything written since. With `catalog/` in a
bucket, the bucket moves on with the new release, so fix forward instead.

### Troubleshooting

- **Always run inside the synced environment** — use `uv run geoservice serve`, never a bare `uvicorn`/`python`. If a stray virtual environment is activated (`echo $VIRTUAL_ENV`), deactivate it; uv warns when `VIRTUAL_ENV` doesn't match the project's `.venv`.

- **Never `pip install` into the venv.** `uv sync` makes the environment *exactly* match the lockfile and removes anything else — so hand-installed packages disappear on the next sync, and a missing package "comes back" after every upgrade. If something is genuinely needed, add it to `[project] dependencies` (or the right extra/group) and re-lock.

- **`ModuleNotFoundError` for `xvec`, `odc`, `dask_geopandas`, `planetary_computer`, `pystac_client`, `stac_validator`, … when running a job** means the `[server]` extra is not fully installed. `openeo-processes-dask` eagerly imports its whole implementation stack, so all of these must be present. Don't add them one by one — the `[server]` extra is the complete, maintained set. Ensure your dependency is `open-geo-service[server]` (with the extra), then:
  ```bash
  uv lock --upgrade-package open-geo-service
  uv sync
  ```
  Verify the stack is complete:
  ```bash
  uv run python -c "import xvec, odc.geo, dask_geopandas, planetary_computer, pystac_client, stac_validator; print('ok')"
  ```

---

## Deployment

There are two ways to get an instance onto a server:

- **Set it up there**, with the commands in the [quick start](quick-start.md).
- **Set it up on your computer first**, in a [git repository](#keep-it-in-a-git-repository), then
  clone it on the server:

    ```bash
    git clone https://github.com/your-org/my-geoservice.git
    cd my-geoservice
    uv sync
    uv run geoservice init
    uv run geoservice serve
    ```

    `.env` is not in the repository. `geoservice init` writes a new one and leaves the files you
    cloned alone. Add your settings and keys to it before you start the server.

Either way, [`geoservice export` and `apply`](copy-an-instance.md) can then give it the same datasets,
schedules and pipelines as an existing instance. They do not copy its configuration or plugins, and
the data is fetched again from its sources.

For containerised deployment, the core open-geo-service repository ships a `Dockerfile`
and a `compose.yml` that can serve as a starting point for packaging an instance. A
dedicated instance Docker guide is planned. In a container the server has to listen on `0.0.0.0`, which
`compose.yml` sets: with `127.0.0.1`, nothing outside the container can reach it. To keep the instance
to one computer, publish its port as `127.0.0.1:9000:9000` instead.

### Who can reach the instance

By default, anyone who can reach the computer on the network can open the instance, and
authentication is off. `geoservice serve` logs a warning while both are true. Choose who should reach
it:

| Who should reach it | What to do |
| --- | --- |
| Only you, on the same computer | Set `HOST=127.0.0.1` in `.env`, and open `http://127.0.0.1:9000` |
| Others on your network | Turn on [authentication](../security/authentication.md), and share `http://<your computer's address>:9000`. Signing in to the web interface from another computer needs HTTPS |
| Anyone on the internet | Turn on [authentication](../security/authentication.md), put a reverse proxy with HTTPS in front, and set `GEOSERVICE_BASE_URL` to the public address. With the proxy on the same computer, also set `HOST=127.0.0.1`, so that the instance is reached only through it |

### Compute limits

Background jobs share the machine with the web server, and usually with the rest of a
laptop, so Open Geo Service bounds how much of it they take. The defaults are chosen for a laptop.

| Setting | Default | Bounds |
| --- | --- | --- |
| `DASK_NUM_WORKERS` | half the cores | Threads for all dask computation in the process, shared by every job and request |
| `GEOSERVICE_MAX_CONCURRENT_JOBS` | 2 | Ingestion, sync, feature refresh, export delivery and openEO batch jobs running at once, together |
| `GEOSERVICE_MAX_JOBS_PER_PRINCIPAL` | `GEOSERVICE_MAX_CONCURRENT_JOBS` | openEO batch jobs one caller may have queued or running, with authentication on ([Limits](../security/authentication.md#limits)) |
| `TOKIO_WORKER_THREADS` | cores | Worker threads of Icechunk's storage runtime |

A job beyond the limit waits queued (`accepted` for ingestion jobs, with the message
"Waiting for a free job slot"; `queued` for openEO jobs) and starts when another finishes.
Synchronous requests such as `POST /result` are not counted as jobs, but their computation
uses the same dask threads.

Memory runs out before CPU does: a zonal statistics job over a country can peak at about
3 GB. On a machine with 8 GB or less, keep `GEOSERVICE_MAX_CONCURRENT_JOBS` at 1 or 2.
Docker Desktop gives its VM only part of the machine's memory, and `compose.yml` sets no
limit of its own, so size the limit to what the VM has. A dedicated server can raise both
settings; more dask threads than half the cores rarely makes reads faster.

Icechunk also starts short-lived I/O threads while it reads and writes files. Their number
follows the amount of concurrent reading, so `DASK_NUM_WORKERS` is what bounds them.
`TOKIO_WORKER_THREADS` is read once, when the process starts: set it in `.env` or the
environment, not at runtime.

### Authentication

An instance reachable by anyone other than its operator needs sign-in: named tokens for machine
clients, an OIDC provider for people, and optionally gated reads or datasets restricted to named
readers. [Authentication](../security/authentication.md) explains how to set it up.

### A reader beside the writer

A second server can serve the data folder another process writes, such as a public server
beside a private worker that ingests and syncs:

```yaml
role: reader
```

A reader takes no writer lease and runs no scheduler, job recovery or statistics pass. It reads
the writer's state database, so it runs on the same machine (see
[SQLite for operational storage](../reference/operational-state.md)). It answers every route
above the public tier with `503`, except `POST /result`, after the caller's tier has been
checked: who may call a route is decided by [Authentication](#authentication), on a reader as on
a writer. The openEO capabilities document leaves out what a reader refuses, `GET /info` reports
`role: reader`, the OpenAPI document marks the closed operations with `x-closed-on-reader`, and
the web interface leaves out its forms.

### One writer per instance

One process writes to an instance's data folder: ingestion, sync, scheduled runs, pipelines and
jobs all run in it. This is a permanent rule, not a current limitation. Writes are periodic and
reads are constant, and reads scale without more writers.

- **The writer** holds the writer lease: a lock on `writer.lock` in the data folder, with who
  holds it in `writer.json` beside it. A server with the default `role: writer` takes it at
  startup, and any other process at its first write (a raster store, a feature
  collection, a table, or a record such as a job). Each keeps it until it exits.
- **A second writer is refused.** A second server on the same data folder (another replica),
  a host command such as `migrate_layout`, or a script that writes stops with an error naming
  the holder, its process id and host. Nothing waits: stop the writer first, or make the
  second server a reader.
- **One worker.** Run a writing server with one uvicorn worker. With `--workers 2`, the second
  worker is refused and uvicorn stops the whole server.
- **Readers run beside it.** Any number of `role: reader` servers can serve the same data
  folder to more users. They take no lease, recover no jobs and refuse every write, so a
  reader never becomes the writer, not even when none is running. It reads the writer's state
  database, so it is not ready (`GET /ready` answers `503`) until the writer has started once. The
  Docker image's health check calls `/ready`, so the container shows as unhealthy until then; an
  orchestrator that restarts unhealthy containers restarts it until the writer is up, which does no
  harm.
- **Different datasets are no exception.** Two writers on different datasets are not
  supported either.

The operating system releases the lock when the writer exits, so a crashed writer never
blocks the next one. A writer that hangs keeps it until it is stopped.

The lock is only seen by processes that share the data folder's filesystem:

- **Docker Desktop (macOS, Windows):** the server runs in a virtual machine, and a process on
  the host probably does not see its lock. Run host commands inside the container
  (`docker compose exec`), not beside it.
- **Network filesystems:** NFS supports the lock when its lock service runs. SMB, Azure Files
  and FUSE mounts such as gcsfuse or s3fs may not. Keep the writer's data folder local.
- **Rolling restarts:** a new writer is refused while the old one runs. On Kubernetes, use the
  `Recreate` deployment strategy rather than `RollingUpdate`, so the old pod stops first.
  Docker Compose stops the old container before starting the new one.

With `catalog/` in an S3 bucket, the writer also holds a lease in the bucket; see
[Run on an S3 bucket](s3-bucket.md#the-writer-lease-in-the-bucket).

To move the writer to another machine, stop the old one, move its `data_dir`, then start the new one
with it. Records, job state and schedules stay in
`data_dir`; only the records are checked.

### On an S3 bucket

`catalog/` can be kept in an S3-compatible bucket instead of the data folder. Where the writer
runs then, public reads, CORS, a CDN in front, backups and restoring are in
[Run on an S3 bucket](s3-bucket.md).

### Reaching a local instance from a hosted page

A public page such as [editor.openeo.org](https://editor.openeo.org) fetching
`http://localhost:9000` is gated by the browser, and there are **two** separate gates, only one
of which the server controls.

**Server side, handled for you.** The instance answers both spellings of the opt-in Chrome has
shipped as the spec evolved, Private Network Access and its successor Local Network Access, for
the origins in `GEOSERVICE_PNA_ORIGINS` (comma-separated; none by default, as the instance serves
its own openEO editor at `/openeo/`).

**Browser side, yours to grant.** Current Chrome additionally requires *user permission* to reach
the loopback address space, and refuses by default. When that is what blocks the request, the
console says:

```
Access to fetch at 'http://localhost:9000/...' from origin 'https://...'
has been blocked by CORS policy: Permission was denied for this request
to access the `loopback` address space.
```

Note the wording: `Permission was denied`, not a missing header. No server change fixes it. The
options are to allow local network access for the site when the browser prompts (or via the icon
in the address bar), to run the page from `localhost` as well so both are in the same address
space, or to expose the instance on a public HTTPS origin.
