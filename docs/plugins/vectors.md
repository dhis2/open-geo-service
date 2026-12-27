# Vector plugins

A vector data source brings in boundaries or points, such as districts, health facilities or
settlements, as a feature collection. It is a function that returns GeoJSON and a dataset template that
names it. The service stores the collection as GeoParquet, describes it in the catalog and
serves it at `GET /features`.

```
plugins/vectors/
├── health_facilities.yaml    # vector dataset template
└── health_facilities.py      # @feature_provider function
```

Two providers are built in: `dhis2` reads organisation units from a DHIS2 instance, and
`overture` reads administrative divisions from Overture Maps. Both are described, with
templates to copy, in [DHIS2 organisation units](../datasets/sources/dhis2-org-units.md) and [Overture Maps](../datasets/sources/overture-maps.md). Write a provider for any other
source.

## Write a provider

A provider is a function registered under a name with `@feature_provider`. It receives the
template's `params` as keyword arguments and returns a GeoJSON FeatureCollection:

```python
# plugins/vectors/health_facilities.py
import httpx

from open_geo_service.features.providers import feature_provider


@feature_provider("moh_facilities")
def moh_facilities(*, url: str) -> dict:
    """Health facilities from the ministry's registry, as GeoJSON."""
    response = httpx.get(url, timeout=60)
    response.raise_for_status()
    return response.json()
```

The name is what templates refer to and what each stored collection records, so keep it stable
when you rename the function. A provider that knows which upstream release it read returns
`(collection, version)` instead, for example `return collection, "2026-09-23.0"`, and that
release becomes the collection's version.

Describe the properties the provider writes, so the published collection says what each column
means. `columns` takes the template's `params` and returns a description per property; a
property it leaves out is published without one:

```python
@feature_provider(
    "moh_facilities",
    columns=lambda params: {
        "id": "Facility identifier in the ministry's registry.",
        "type": "Kind of facility: hospital, health centre or health post.",
    },
)
```

Explain coded values in the description, or say that the source does not define them. The
descriptions appear in the collection's `table:columns`.

Each feature must carry the identifier the template's `id_property` names, once per collection.
The service checks this on the way to disk and refuses a collection with a missing or duplicated
id, since values aggregated to the wrong feature would otherwise go unnoticed.

## Declare a template

```yaml
# plugins/vectors/health_facilities.yaml
- id: health_facilities
  name: Health facilities
  description: Public health facilities from the national facility registry.
  license: CC-BY-4.0
  providers:
    - name: Ministry of Health
      url: https://registry.example.org
      roles: [producer, licensor]
  source_url: https://registry.example.org
  id_property: code
  provider: moh_facilities
  params:
    url: https://registry.example.org/facilities.geojson
```

| Field | Required | Meaning |
|---|---|---|
| `id` | yes | The collection id, used in its URLs |
| `name` | yes | The name people see |
| `id_property` | yes | The property that identifies each feature |
| `provider` | no | The `@feature_provider` name to call |
| `params` | no | Keyword arguments for the provider |
| `source_url` | with `provider` | The source's own page, published as the collection's `via` link |
| `description`, `license`, `attribution`, `providers` | no | Shown on the data source's page in the web app and in the catalog, `attribution` as the collection's `sci:citation` |
| `keywords` | no | Words that describe the data's subject, added to the STAC collection's `keywords` |

A template without a `provider` only describes a collection that an operator registers by hand;
nothing refreshes it. A template with the same `id` as a built-in one replaces it.

## Fetch and use it

Fetch the collection with **Fetch** on the data source's page in the web app (**Data sources**), or with
`POST /features/{id}/refresh` (add `Prefer: respond-async` to run it as a background job). Fetch
again when the source changes.

The collection is then listed at `GET /features/{id}`, its features served as GeoParquet at
`GET /features/{id}/data.parquet`, published in the catalog like any dataset, and loaded in a process graph with `load_features`, for example to
aggregate a raster to each district.

To share a provider across instances, package it (see [Plugin packages](packages.md)).
