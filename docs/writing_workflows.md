# Workflows

A workflow saves a chain of processes under a name, with parameters, so anyone can run it again
in one call. Add one when your country repeats the same analysis, such as a seasonal rainfall
total per district or an index built from several datasets. It is listed beside the
[built-in workflows](workflows.md) and runs the same way, from any openEO client, the openEO
Web Editor, a pipeline or a [derived dataset](derived_datasets.md).

A workflow is an openEO user-defined process (UDP): a JSON process graph with an id and
parameters. It is listed at `GET /process_graphs` and called by its id in any process graph,
like a standard openEO process.

---

## Anatomy of a workflow

A workflow is a JSON file with an `id`, a list of `parameters`, and a `process_graph`:

```json
{
  "id": "monthly_precipitation",
  "summary": "Aggregate daily precipitation to monthly totals",
  "parameters": [
    {
      "name": "collection_id",
      "description": "Dataset id to load",
      "schema": { "type": "string" }
    }
  ],
  "process_graph": {
    "load": {
      "process_id": "load_collection",
      "arguments": { "id": { "from_parameter": "collection_id" } }
    },
    "aggregate": {
      "process_id": "aggregate_temporal_period",
      "arguments": {
        "data": { "from_node": "load" },
        "period": "month",
        "reducer": {
          "process_graph": {
            "sum": {
              "process_id": "sum",
              "arguments": { "data": { "from_parameter": "data" } },
              "result": true
            }
          }
        }
      },
      "result": true
    }
  }
}
```

Calling it from a process graph is a single node:

```json
{
  "process_graph": {
    "1": {
      "process_id": "monthly_precipitation",
      "arguments": { "collection_id": "chirps3_precipitation_daily" },
      "result": true
    }
  }
}
```

---

## Creating a workflow

### Via file (recommended for instance repos)

Add a `.json` file to your instance `plugins/workflows/` directory:

```
my-instance/
└── plugins/
    └── workflows/
        └── aggregate_for_dhis2.json
```

Configure `plugins_dir` in `geoservice.yaml`:

```yaml
plugins_dir: ./plugins/
```

The workflow appears in `GET /process_graphs` immediately on the next request — no restart required.

### Via API

```bash
curl -X PUT http://127.0.0.1:9000/process_graphs/monthly_precipitation \
  -H "Content-Type: application/json" \
  -d @monthly_precipitation.json
```

---

## Three sources of workflows

Workflows are loaded from three places, each overriding the previous on id collision:

| Source | Location | Loaded |
|---|---|---|
| Built-in | `open_geo_service/plugins/workflows/` | At startup |
| Instance plugin | `plugins_dir/workflows/` | On each request |
| Runtime-registered | `PUT /process_graphs/{id}` | Immediately |

**Instance plugin workflows** (files in `plugins_dir/workflows/`) are re-read on every `GET /process_graphs` call — no restart needed to pick up changes.

**Runtime-registered workflows** are created via the `PUT /process_graphs/{id}` API and stored in the instance data directory. They disappear if the data directory is wiped.

---

## API reference

| Method | Path | Description |
|---|---|---|
| `GET` | `/process_graphs` | List all workflows |
| `GET` | `/process_graphs/{id}` | Get one workflow |
| `PUT` | `/process_graphs/{id}` | Create or replace a workflow; the body must include a non-empty `process_graph` |
| `DELETE` | `/process_graphs/{id}` | Delete a runtime-registered workflow |

> Note: `DELETE` only removes runtime-registered workflows. Built-in and plugin workflows are read from their files, and deleting one through the API returns `403`; remove the file instead. Deleting a runtime-registered workflow that replaces a built-in or plugin workflow brings that one back.
