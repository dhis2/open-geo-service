# Overture Maps: administrative divisions

| Property             | Value                                                                   |
| -------------------- | ----------------------------------------------------------------------- |
| **Collection ID**    | `overture_divisions`                                                    |
| **Item type**        | Feature collection (GeoParquet), not a raster                           |
| **Identity**         | `id_property: id` — Overture's own division id                          |
| **Spatial coverage** | Global; extracted for this instance's configured extent                 |
| **Version**          | The Overture release read, e.g. `2026-11-18.0`                          |
| **Licence**          | ODbL-1.0 — attribution **and** share-alike                              |
| **Source**           | [Overture Maps divisions](https://docs.overturemaps.org/guides/divisions/) |
| **Credentials**      | None |

Registered collections are served under `GET /features` and loaded inside a process graph by id
with `load_features`.

**Pick one administrative level.** A bounding-box window returns every level that overlaps it, so
the shipped template filters to a single `subtype`, coarsest first: `country`, `dependency`,
`region`, `county`, `localadmin`, `locality`, `macrohood`, `neighborhood`.

**A window crosses borders.** The bbox is a rectangle, not a country outline, so a neighbouring
country's divisions come back too. Add `country` to `filters` when that matters.

```yaml
- id: overture_divisions
  name: Administrative divisions (Overture Maps)
  license: ODbL-1.0
  attribution: © OpenStreetMap contributors, © Overture Maps Foundation
  source_url: https://docs.overturemaps.org/guides/divisions/
  id_property: id
  provider: overture
  params:
    theme: divisions
    filters: { subtype: county, country: SL }
```

**Refreshing** — Overture publishes monthly and the release id *is* the recorded version, so
comparing what an instance holds against the latest release answers "is this stale" without
reading the data. Each provider run reads the latest release. A feature collection is not on the
raster sync path — `POST /sync/{id}` refuses it — so refreshing means re-running the provider:
**Fetch** on its template page, or `POST /features/{id}/refresh` (add `Prefer: respond-async` to
run it as a background job). A template may name a `release`, but Overture keeps only its latest
few, about two months of them, so a named release stops working once Overture removes it and is
then refused with the releases there are.

**Other themes** — the provider is generic: `theme` selects the family (`divisions`, `buildings`,
`places`, `transportation`, `addresses`, `base`) and resolves to the type worth extracting, or
name `type` outright. Only `divisions` is shipped as a template.

**Licence obligation** — ODbL because divisions incorporate OpenStreetMap. The `license` and
`attribution` fields are the obligation, not decoration: publishing an extract without surfacing
them is a breach, and share-alike attaches to a publicly served derived database.
