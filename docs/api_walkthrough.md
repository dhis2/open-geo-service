# Try the API

This walkthrough ingests a month of CHIRPS3 rainfall, extends it with sync, and then does the same
with a WorldPop release, checking each answer on the way. Each step is one request; the
[API reference](managed_data_api_guide.md) describes the fields in full.

It assumes an instance on `http://127.0.0.1:9000` (`make run`) with an extent configured, an
operator credential if the instance requires one (see [Authentication](authentication.md)), and
`jq`. Keep the ranges small: every step fetches from the data provider.

## 1. Check the extent

```bash
curl -s "http://127.0.0.1:9000/extent" | jq
```

Every ingestion is clipped to this bounding box.

## 2. Ingest a month of CHIRPS3

```bash
curl -s -X POST "http://127.0.0.1:9000/ingestions" \
  -H "Content-Type: application/json" \
  -d '{
    "dataset_id": "chirps3_precipitation_daily",
    "start": "2024-01-01",
    "end": "2024-01-31",
    "publish": true
  }' | jq
```

Expected:

- `status` is `completed`
- `dataset.dataset_id` is `chirps3_precipitation_daily`
- `dataset.extent.temporal.end` is `2024-01-31`

To run it as a background job instead, add `-H "Prefer: respond-async"` and follow the
`Location` header to `/ingestions/jobs/{job_id}`.

## 3. Read the dataset and its STAC collection

```bash
curl -s "http://127.0.0.1:9000/datasets/chirps3_precipitation_daily" | jq
curl -s "http://127.0.0.1:9000/stac/rasters/chirps3_precipitation_daily/collection.json" | jq
curl -s "http://127.0.0.1:9000/icechunk/chirps3_precipitation_daily/repo" -o /dev/null -w "%{http_code}\n"
```

The dataset lists one version, the collection names the Icechunk repository as its `icechunk`
asset, and the repository's `repo` file answers `200`.

## 4. Plan a sync

```bash
curl -s "http://127.0.0.1:9000/sync/chirps3_precipitation_daily/plan?end=2024-02-10" | jq
```

Expected:

- `sync_kind` is `temporal`
- `action` is `append`
- `reason` is `new_periods_available_for_append`
- `current_start` is `2024-01-01` and `current_end` is `2024-01-31`
- `target_end` is `2024-02-10`, with `target_end_source` `request`
- `delta_start` is `2024-02-01` and `delta_end` is `2024-02-10`

Nothing is fetched or written by a plan. Without `end`, the target is today in the dataset's
period format (`target_end_source` `default_today`), lowered to the last period the source has
(`plugin_availability`). Pass an explicit `end` when testing, so the result does not depend on the
day you run it.

## 5. Run the sync

```bash
curl -s -X POST "http://127.0.0.1:9000/sync/chirps3_precipitation_daily" \
  -H "Content-Type: application/json" \
  -d '{"end": "2024-02-10", "publish": true}' | jq
```

Expected:

- `status` is `completed`
- `sync_detail.action` is `append`, with `delta_start` `2024-02-01` and `delta_end` `2024-02-10`
- `dataset.dataset_id` is still `chirps3_precipitation_daily`
- `dataset.versions` has a newer version, and `dataset.extent.temporal.end` is `2024-02-10`

The append writes only the new periods to the store's `ingest` branch, then publishing moves
`main` to it, so readers see the whole update or none of it (see
[Versions, branches and rollback](managed_data_api_guide.md#versions-branches-and-rollback)).

Run it again with `"end": "2024-02-20"`: `current_end` is now `2024-02-10`, and the delta is
`2024-02-11` to `2024-02-20`.

## 6. See a sync with nothing to do

```bash
curl -s "http://127.0.0.1:9000/sync/chirps3_precipitation_daily/plan?end=2024-02-20" | jq
```

Expected: `action` is `no_op`, `reason` is `no_new_period`, and `message` says the target is
already covered. Carried out, such a sync answers `status: up_to_date`.

## 7. Ingest and sync a WorldPop release

WorldPop is a `release` dataset: each version of the data is a release with an identity, and a
sync rebuilds the dataset rather than appending to it.

```bash
curl -s -X POST "http://127.0.0.1:9000/ingestions" \
  -H "Content-Type: application/json" \
  -d '{"dataset_id": "worldpop_population_global2_100m", "start": "2020", "end": "2020", "publish": true}' | jq

curl -s "http://127.0.0.1:9000/sync/worldpop_population_global2_100m/plan?end=2021" | jq
```

Expected for the plan:

- `sync_kind` is `release`
- `action` is `rematerialize` and `reason` is `new_release_available`
- `target_end` is `2021`

```bash
curl -s -X POST "http://127.0.0.1:9000/sync/worldpop_population_global2_100m" \
  -H "Content-Type: application/json" \
  -d '{"end": "2021", "publish": true}' | jq
```

Expected: `status` is `completed` and `sync_detail.action` is `rematerialize`.

## 8. Read the release identity

```bash
curl -s "http://127.0.0.1:9000/sync/worldpop_population_global2_100m/plan?end=2021" | jq \
  '{action, reason, current_version, target_version}'
```

Expected:

- `current_version` and `target_version` are both `{"value": "R2025A", "authority": "worldpop"}`
- `action` is `no_op` and `reason` is `no_new_release`: with matching releases, the periods decide

To see a release change drive a sync, edit the template's `sync.version.value` (and the plugin's
matching `ingestion.params.revision`) to a published revision and plan again. Expected:

- `action` is `rematerialize` and `reason` is `release_version_changed`
- `target_end` is the current coverage end: a version change rewrites the existing span rather
  than shortening it

If the source has not published the declared revision, the plan is `no_op` with `reason:
release_version_unavailable`, and the sync answers `status: waiting_for_source`, provided the
plugin's `periods()` reports availability for that revision (see
[Release identity](managed_data_api_guide.md#release-identity)).
