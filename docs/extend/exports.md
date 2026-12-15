# Export plugins

This page is for developers who want Open Geo Service to write results in a new format, or send
them to a new system, such as a national database, a file store or another information system.
An export plugin does that. You will write a Python class that renders a computed result to
bytes, and, if the plugin should also send what it renders, add delivery and the hooks that make
it a pipeline destination.

Two export plugins are built in: `dhis2`, which renders and delivers DHIS2 data values (see
[Import to DHIS2 and Chap](../deliver/dhis2-and-chap.md#how-the-dhis2-export-maps-values) for how it maps
values), and `table`, which keeps a result as a table dataset in this instance. Read them in
`open_geo_service/exports/dhis2_renderer.py`, `dhis2_destination.py` and `table.py`.

## How exports are used

An export plugin renders through a **named export**: a mapping, owned by a
[pipeline](../automate/pipelines.md) under the pipeline's own id. The pipeline's destination plugin compiles
its settings into that mapping each time the pipeline validates. Named exports work with
synchronous `POST /result` and with batch jobs.

Rendering and delivery are separate:

- **Rendering** turns a computed result into a payload. Any process graph can render through a
  pipeline's named export by passing the pipeline id to `save_result`; that uses the validated
  mapping, but does not run the pipeline's workflow or send anything. The graph's observed source
  must match the dataset the pipeline declares. Rendering does not contact the destination,
  resolve a credential or run another aggregation.
- **Delivery** sends a saved payload to the destination. It always goes through a pipeline: the
  pipeline's own runs, or `POST /exports/{export_id}` for another saved job (see
  [Deliver a saved export](#deliver-a-saved-export)).

A client can also import a rendered payload itself. For a one-off payload without a pipeline,
pass an ad-hoc mapping to `save_result`; Open Geo Service renders and returns it, but cannot
deliver it.

## Write a render-only plugin

Export plugins implement `BaseExportPlugin` and expose an instance named `plugin` in each
module:

```python
import json

from open_geo_service.exports import BaseExportPlugin, RenderedExport


class SummaryExport(BaseExportPlugin):
    id = "summary"
    format = "SUMMARYJSON"
    extension = ".json"
    media_type = "application/json"

    def validate_mapping(self, mapping):
        if mapping:
            raise ValueError("Summary export does not accept mapping fields")
        return {}

    def render(self, data, mapping):
        payload = {"variables": list(data.data_vars)}
        return RenderedExport(json.dumps(payload).encode(), record_count=len(data.data_vars))


plugin = SummaryExport()
```

`render` receives the computed result and the validated mapping. It returns bytes and
non-negative `record_count` / `skipped_count` values. The framework owns file paths,
persistence and HTTP response metadata. Both methods must be pure: no network calls, credential
resolution, file writes or delivery. Keep invocation state local, because plugin instances may
be shared by concurrent jobs.

The format is advertised in `GET /file_formats` with its `export` parameter. A pipeline whose
destination is the plugin owns a named export of it (see
[Act as a pipeline destination](#act-as-a-pipeline-destination)); a graph then uses
`save_result(format="SUMMARYJSON", options={"export": "<pipeline id>"})`. Without a pipeline, a
hand-written graph uses the format with its ad-hoc options.

Format identifiers use uppercase letters, digits and underscores. File extensions are a dot
followed by lowercase letters or digits; Zarr directories are not allowed. Media types use
`type/subtype` without parameters.

### Where the plugin goes and how it loads

Put the module in `plugins_dir/exports/` on your instance, or in `<package>/exports/` of an
[installable package](installable-plugins.md) (with an `__init__.py`; no separate entry point is
needed). Relative helper imports work; start helper filenames with `_` so they are not loaded as
plugins.

Plugins load built-in first, then installed packages, then `plugins_dir`, each sorted by name; a
later plugin with the same id replaces an earlier one. A module that fails to import, or has no
valid `plugin`, is logged and skipped, and an earlier plugin with the same id stays in use.
Restart the service after changing plugin code. Plugin code is Python installed by the operator
and must be trusted by the deployment.

## Deliver to a destination

A plugin that also sends what it renders adds three things:

- `supports_delivery = True`. Without it the delivery endpoint refuses the plugin, and a
  pipeline using it cannot go live: it renders only.
- A `version` string. A saved payload can be delivered only when its manifest records the
  plugin's version, and only by the same version. Change it when the payload's meaning changes.
- `send(payload, target, *, dry_run=False, context=None)`, which delivers the payload and returns
  an `ExportReport` of what the destination accepted. The default raises
  `NotImplementedError`.

`target` is what `delivery_target` returns for the target the saved export was bound to (see
the hook table below). `context` is a `DeliveryContext` with progress, cancellation and
checkpoint hooks, so a long delivery can resume where it stopped; `send` must also work with
`context=None`. Set `supports_dry_run = True` when `send(dry_run=True)` has the destination
validate without storing anything, and `redelivery_safe = True` when sending the same payload
twice has the same effect as sending it once.

```python
import hashlib
import os
from datetime import UTC, datetime
from pathlib import Path

from open_geo_service.exports import ExportOutcome, ExportReport


class SummaryToFolder(SummaryExport):
    id = "summary-folder"
    format = "SUMMARY_FOLDER"
    version = "1"
    supports_delivery = True
    supports_dry_run = True
    redelivery_safe = True

    def target_binding(self, references):
        return {"folder": "summary-outbox"}

    def delivery_target(self, binding):
        return Path(os.environ["SUMMARY_OUTBOX"])

    def send(self, payload, target, *, dry_run=False, context=None):
        started = datetime.now(UTC).isoformat()
        digest = hashlib.sha256(payload).hexdigest()
        if not dry_run:
            (target / f"{digest}.json").write_bytes(payload)
        return ExportReport(
            plugin_id=self.id,
            dry_run=dry_run,
            outcome=ExportOutcome.DRY_RUN if dry_run else ExportOutcome.SUCCESS,
            payload_sha256=digest,
            submitted=1,
            imported=0 if dry_run else 1,
            created_at=started,
            finished_at=datetime.now(UTC).isoformat(),
        )


plugin = SummaryToFolder()
```

Delivery always goes through a pipeline's named export, so a delivering plugin is also a
pipeline destination: it implements the hooks in the next section.

## Act as a pipeline destination

A [pipeline](../automate/pipelines.md) delivers through an export plugin and never interprets the
destination's settings itself. A plugin becomes a pipeline destination by overriding these
hooks of `BaseExportPlugin`:

| Hook | Purpose |
|---|---|
| `destination_settings_schema()` | JSON Schema of the settings; drives the pipeline form. Returning `None` (the default) means "not a destination". |
| `pipeline_settings_form()` | Optional presentation for the settings: title and description, sections, field order, labels, help text and widget hints. Returning `None` keeps schema-derived defaults. |
| `lookup_options(lookup, settings, query, row=None)` | The choices for a `lookup` field as the form types, from the settings entered so far. For a column of a `rows` field, `row` holds the values entered in the asking row, so a choice can follow its neighbour (DHIS2 offers the chosen data element's category option combos). May contact the destination; raise `ValueError` naming what is missing. |
| `lookup_labels(lookup, settings, values)` | How stored lookup values read at the destination, by value. Called at validation; the labels are kept with the result so pages never wait for the destination. |
| `export_definition(settings, context)` | Compile the settings into an export definition (mapping plus `dataset`/`org_units`/`connection` references), resolved as the pipeline's named export. Pure; raise `ValueError` for bad settings. |
| `check_destination(settings, context)` | Destination-side checks run on save, re-check and going live, returned as `DestinationCheck`s. May contact the destination; turn failures into `fail` checks rather than raise. |
| `preview(content, settings, context, labels, limit)` | A few rendered records for the dry-run summary. A cell may be `{"value", "label"}` so an identifier shows by name. `labels` are the names `lookup_labels` resolved at the last validation, so the destination need not be asked again. |
| `send(payload, target, *, dry_run, context)` | Deliver a saved payload; see [Deliver to a destination](#deliver-to-a-destination). Needed, with `supports_delivery = True` and a `version`, for a pipeline to go live. |
| `target_binding(references)` | Credential-free identity of the target the export's references name. Recorded in each saved export's manifest and compared before delivery, so a moved target is refused. Default: the `connection` reference as a named DHIS2 connection, `{connection_id, url_sha256}`. |
| `delivery_target(binding)` | What `send` receives for that binding, for both a delivery and a pipeline dry run. Default: the named connection's id. |
| `supports_delivery` | `True` when the plugin implements `send`. Default `False`: the plugin renders only. |
| `version` | The plugin's version, recorded in each saved export's manifest. Delivery refuses a manifest without one, or with another. |
| `supports_dry_run` | `True` when `send(dry_run=True)` has the destination validate without storing. Without it a pipeline dry run only renders. |
| `redelivery_safe` | `True` when sending the same payload twice leaves the destination as sending it once (an upsert). Only then may an operator send a pipeline delivery again after an unconfirmed outcome. |

The target hooks apply to every delivery, not only pipelines. The defaults bind a named DHIS2
connection; a plugin delivering anywhere else, such as a database or a file store, overrides
both, as the built-in `table` destination does for this instance's own table store.

`context` is a `DestinationContext`: the pipeline's export id, the datasets its workflow binds
(id, variable, cadence, units) and the feature collections it binds. Import it, and the other
types the hooks use, from `open_geo_service.exports`:

```python
from open_geo_service.exports import DestinationCheck, DestinationContext, LookupOption
```

### Configure the plugin's pipeline settings

JSON Schema decides property names, types, required values, enums and validation.
`pipeline_settings_form()` only controls presentation. It returns `PipelineSettingsForm` with
ordered `SettingsFormSection`s and optional `SettingsFormField` overrides:

```python
from open_geo_service.exports import (
    PipelineSettingsForm,
    SettingsFormField,
    SettingsFormSection,
)


def pipeline_settings_form(self):
    return PipelineSettingsForm(
        title="Object storage",
        description="Write each completed result to a configured bucket.",
        sections=(
            SettingsFormSection(
                title="Target",
                description="Where the rendered result is stored.",
                fields=("bucket", "prefix"),
            ),
        ),
        fields=(
            SettingsFormField(name="bucket", label="Bucket", widget="select"),
            SettingsFormField(name="prefix", label="Key prefix", help_text="No leading slash."),
        ),
    )
```

Top-level field names refer to properties in the settings schema. A dotted name such as
`series.data_element` customises a column of an array-of-objects field. Supported widget hints are
`text`, `select`, `checkbox`, `textarea`, `json`, `rows` and `lookup`. A hint is used only
when it is compatible with the property's schema shape; unknown or incompatible hints fall
back to the schema-derived control. Schema properties left out of the declared sections are
added under **Additional settings**, so presentation metadata cannot hide a setting.
Properties marked `deprecated: true` remain valid for stored configuration but are not offered
for new input.

Choices remain part of the schema's `enum`. A plugin can derive that enum from instance
configuration each time `destination_settings_schema()` is called, as the built-in DHIS2
plugin does for named connections. The schema and form hooks must not contact the destination.
Use `option_labels` on `SettingsFormField` when enum values need friendlier labels.

### Choose a setting from the destination

A string setting whose values live at the destination, such as a DHIS2 data element, is declared
with `widget="lookup"` and a `lookup` name of the plugin's choosing:

```python
SettingsFormField(
    name="series.data_element",
    label="Data element",
    widget="lookup",
    lookup="data_elements",
)
```

The form then searches the destination as the operator types, through
`lookup_options(lookup, settings, query, row=None)`. `settings` are the form's values so far,
read the same way a save reads them but neither complete nor validated, so the plugin takes from
them only what the search needs: the built-in DHIS2 plugin reads the connection, and the data
set when one is chosen, to narrow the data elements to that set. Each `LookupOption` carries the
`value` that is stored, the `label` the operator sees and an optional `detail` such as a period
or value type. The value stays typeable by hand, so a pasted id keeps working.

When a pipeline is validated the core calls `lookup_labels(lookup, settings, values)` for every
lookup field with a stored value and keeps the answer on the validation result, by field path
(`data_set`, `series.data_element`) and value. The pipeline page and the edit form show those
labels beside the stored values and never contact the destination to render. A lookup that
fails to resolve is logged and left out; it is never a check.

Destination settings are stored in pipeline records and returned by the API. They must not
contain passwords, tokens or other credentials. Keep credentials in the instance's connection
configuration and expose only a connection reference in the destination schema.

## Saved results and delivery eligibility

Each batch render writes a fresh payload and a versioned JSON manifest, then atomically
replaces `.export.json` as the pointer to them. The manifest records payload and mapping
digests, the plugin's identity and version, record counts and periods, the source job, public
configuration references, a credential-free target fingerprint, and the execution provenance
Open Geo Service processes record. The payload and manifest are both exposed as job result
assets. Synchronous rendering returns the payload directly, without a manifest.

Execution provenance records observed managed datasets, Icechunk snapshot ids, hashes of
inline spatial features, and the method of each spatial aggregation (`aggregate_spatial` and
`aggregate_spatial_weighted`), where those inputs pass through Open Geo Service's own processes.
The manifest lists evidence that is unavailable; declarations alone do not prove aggregation
semantics or per-output lineage.

Delivery accepts only completed jobs with intact payloads and manifests whose mapping, plugin
version, target, references and process graph still match. It holds a lease across processes
that prevents the job from being updated, rerun or deleted while a delivery reads it.

## Deliver a saved export

A pipeline delivers its own runs. To deliver another completed job saved through a pipeline's
export, submit it:

```http
POST /exports/rainfall-monthly
Idempotency-Key: rainfall-job-123-validation
Content-Type: application/json

{"job_id": "job-123", "dry_run": true}
```

The response is `202 Accepted` with a delivery job id and status/report URL. The source job
also links to that delivery. Inspect `report.outcome`, which distinguishes success, dry-run
validation, partial imports, rejection, cancellation and unknown remote outcomes. A dry run can
be rejected; its counts describe validation rather than saved writes. Use a new idempotency key
to request the actual delivery with `dry_run: false`. Reports are at
`/exports/{export_id}/jobs/{delivery_job_id}`.

A delivery's job and its reservation are stored together before the job is queued. Repeating
a key returns the original job; changing its source, manifest or mode is a conflict. The worker
checks the exact manifest captured at submission, so rendering the source again while a
delivery is queued requires a new submission.

Delivery and reports need the operator tier and are closed on a reader (see
[Authentication](../security/authentication.md)).
