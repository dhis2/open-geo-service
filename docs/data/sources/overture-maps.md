# Overture Maps: administrative divisions

Overture Maps publishes open map data, including administrative boundaries drawn from
OpenStreetMap and other sources. This data source extracts one administrative level for the
instance's area, as zones to aggregate raster data to when no other set of boundaries is at hand.

| Property             | Value                                                                   |
| -------------------- | ----------------------------------------------------------------------- |
| **Collection ID**    | `overture_divisions`                                                    |
| **Item type**        | Feature collection (GeoParquet), not a raster                           |
| **Identity**         | `id_property: id` — Overture's own division id                          |
| **Spatial coverage** | Global; extracted for the instance's extent and country             |
| **Version**          | The Overture release read, e.g. `2026-11-18.0`                          |
| **Licence**          | ODbL-1.0 — attribution **and** share-alike                              |
| **Source**           | [Overture Maps divisions](https://docs.overturemaps.org/guides/divisions/) |
| **Credentials**      | None |

Registered collections are served under `GET /features` and loaded inside a process graph by id
with `load_features`.

**Pick one administrative level.** A bounding-box window returns every level that overlaps it, so
the shipped template filters to a single `subtype`, coarsest first: `country`, `dependency`,
`region`, `county`, `localadmin`, `locality`, `macrohood`, `neighborhood`.

**Select divisions by name.** `name` in `filters` keeps the divisions with those names (Overture's
primary name, published as `name`), for example `filters: { subtype: county, name: [Oslo, Bergen] }`.
A name that matches no division is refused, so check its spelling against Overture's.

**One country by default.** The bounding box is a rectangle, not a border, so it also covers
neighbouring countries. The provider keeps only the instance's own country, `extent.country_code`
in the [instance configuration](../../operate/instance-guide.md#step-4-configure-the-instance), when one is
set. Set `country` in `params` to name another country, or `country: any` to keep the neighbours
for an extent that is deliberately transboundary. The shipped template:

```yaml
- id: overture_divisions
  name: Administrative divisions (Overture Maps)
  description: >-
    Administrative boundaries for this instance's extent, from Overture Maps. One
    administrative level, chosen by the `subtype` filter. Overture publishes monthly; the
    release read is the collection's version.
  license: ODbL-1.0
  attribution: © OpenStreetMap contributors, © Overture Maps Foundation
  providers:
    - name: Overture Maps
      url: https://overturemaps.org
      roles: [producer, licensor]
  source_url: https://docs.overturemaps.org/guides/divisions/
  source_stac: https://stac.overturemaps.org/{version}/divisions/division_area/collection.json
  id_property: id
  provider: overture
  params:
    theme: divisions
    filters:
      subtype: county
```

**Refreshing** — Overture publishes monthly and the release id *is* the recorded version, so
comparing what an instance holds against the latest release answers "is this stale" without
reading the data. Each provider run reads the latest release. A feature collection is not on the
raster sync path — `POST /sync/{id}` refuses it — so refreshing means re-running the provider:
**Fetch** on its data source page, or `POST /features/{id}/refresh` (add `Prefer: respond-async` to
run it as a background job). A template may name a `release`, but Overture keeps only its latest
few, about two months of them, so a named release stops working once Overture removes it and is
then refused with the releases there are.

**Other themes** — the provider is generic: `theme` selects the family (`divisions`, `buildings`,
`places`, `transportation`, `addresses`, `base`) and resolves to the type worth extracting, or
name `type` outright. Only `divisions` is shipped as a template.

**Licence obligation** — ODbL because divisions incorporate OpenStreetMap. The `license` and
`attribution` fields are the obligation, not decoration: publishing an extract without surfacing
them is a breach, and share-alike attaches to a publicly served derived database.
