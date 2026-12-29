# Workflow plugins

A workflow saves a chain of processes under a name, with parameters, so anyone can run it again
in one call. Add one when your country repeats the same analysis, such as a seasonal rainfall
total per district or an index built from several datasets. It is listed beside the
[built-in workflows](../analysis/workflows.md) and runs the same way, from any openEO client, the openEO
Web Editor, a pipeline or a [derived dataset](../datasets/derived-datasets.md).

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

The workflow appears in `GET /process_graphs` on the next request, with no restart.

### Via API

```bash
curl -X PUT http://127.0.0.1:9000/process_graphs/monthly_precipitation \
  -H "Content-Type: application/json" \
  -d @monthly_precipitation.json
```

A workflow stored this way is owned by whoever stored it. `PUT` refuses an id a predefined
process already uses (`400`), and, unless you are an operator, the id of a built-in or plugin
workflow or of another user's stored workflow (`403`).

---

## Four sources of workflows

Workflows come from four places. Each overrides the ones before it when two have the same id:

| Source | Location | Read |
|---|---|---|
| Built-in | `open_geo_service/plugins/workflows/` | On each request |
| Installed package | `workflows/` in a package with an `open_geo_service.plugins` entry point (see [Plugin packages](packages.md)) | On each request; a newly installed package after a restart |
| Instance plugin | `plugins_dir/workflows/` | On each request |
| Stored | `PUT /process_graphs/{id}` | Immediately |

Workflow files are read on every request, so a changed or added file needs no restart.

**Stored workflows** are kept in the instance's state database. A stored workflow is listed to its
owner and to operators; built-in, package and instance plugin workflows are listed to everyone.
The listing marks each with `stored`, so a client can tell the workflows this instance holds
from those its files give. An [instance manifest](../setup/copy-an-instance.md) copies the
stored ones to another instance.

---

## API reference

| Method | Path | Description |
|---|---|---|
| `GET` | `/process_graphs` | List the workflows you may see |
| `GET` | `/process_graphs/{id}` | Get one workflow |
| `PUT` | `/process_graphs/{id}` | Create or replace a workflow; the body must include a non-empty `process_graph`. A workflow that would call itself, directly or through the workflows it calls, is refused with `400` |
| `DELETE` | `/process_graphs/{id}` | Delete a stored workflow you own |

> Note: `DELETE` removes only a stored workflow you own; an operator can remove any stored workflow. Built-in and plugin workflows are read from their files, and deleting one through the API returns `403`; remove the file instead. Deleting a stored workflow that replaces a built-in or plugin workflow brings that one back.
