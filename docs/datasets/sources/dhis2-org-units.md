# DHIS2: organisation units

The built-in `dhis2` provider fetches organisation units with their boundaries from a DHIS2
instance and stores them as a feature collection (GeoParquet). Each feature's id is the DHIS2 UID
(`id_property: id`), so values aggregated to these boundaries can go straight back into DHIS2 as
`orgUnit`. It needs the `dhis2` extra (`open-geo-service[dhis2]`) and a named connection. No
template is shipped, since the DHIS2 instance is yours: you declare one, as below.

**1. Configure the connection** in the instance configuration, `geoservice.yaml` (the file
`GEOSERVICE_CONFIG` names, see the [instance guide](../../setup/instance-guide.md#step-4-configure-the-instance)), with the token in the environment (see
[named connections](../../integrations/dhis2-and-chap.md#named-connections-for-server-side-plugins)):

```yaml
dhis2_connections:
  - id: national-hmis
    url: https://hmis.example.org/dhis
    token_env: DHIS2_IMPORT_TOKEN
```

**2. Declare a template** in the `vectors/` folder of your `plugins_dir`. Templates there are
read only when `plugins_dir` is set in `geoservice.yaml`, for example `plugins_dir: ./plugins`;
then add `plugins/vectors/districts.yaml`:

```yaml
- id: districts
  name: Districts (DHIS2 level 2)
  description: >-
    The districts of the national HMIS hierarchy, fetched with their boundaries from DHIS2.
    Each feature's id is the organisation unit UID, so values aggregated to a district go
    back to DHIS2 as its orgUnit.
  providers:
    - name: National HMIS (DHIS2)
      url: https://hmis.example.org/dhis
      roles: [producer, host]
  source_url: https://hmis.example.org/dhis
  id_property: id
  provider: dhis2
  params:
    connection: national-hmis
    level: 2
```

`source_url`, the page the features come from, is required of every template with a provider: it is
published as the collection's `via` link. `description` and the first `providers` entry are what
the Datasets page shows under the collection's name; both are optional.

`level` and `parent` select the organisation units:

- `level: 2` fetches every unit at level 2.
- `level: [2, 3]` fetches several levels into one collection.
- Without `level`, every level of the hierarchy is fetched, from the root down to the facilities.
- `parent: <UID>` keeps the units below one organisation unit, at the levels asked for or at
  every level below it.

**Several levels in one collection.** Aggregating a raster over a collection with several levels
gives a value for every organisation unit in one table: polygons are aggregated one by one, so
a district and the chiefdoms inside it each get their own value, and points (facilities) take the
value of the cell they fall in. Each feature keeps its `level` and `parent`, so a reader
can pick one level's rows. A table holds one row per organisation unit, period and reducer, and each
write rewrites the whole table, so daily values for thousands of facilities over several years
grow too large for a laptop. For a table, keep to the top levels, here districts and chiefdoms:

```yaml
- id: admin_units
  name: Districts and chiefdoms (DHIS2 levels 2 and 3)
  source_url: https://hmis.example.org/dhis
  id_property: id
  provider: dhis2
  params:
    connection: national-hmis
    level: [2, 3]
```

**3. Fetch it** with **Fetch** on the data source page, or `POST /features/districts/refresh` (add
`Prefer: respond-async` to run it as a background job). Fetch again when the hierarchy changes in
DHIS2.

**What it checks.** DHIS2 leaves out organisation units that have no geometry. The provider counts
them with a second request and logs how many were skipped, naming a few, so a gap is visible
rather than silent; if none of the selected units has a geometry, the fetch fails. A unit with no
UID, or the same UID twice, is refused with its name. The other DHIS2 properties (`code`, `name`,
`level`, `parent`, `parentGraph`, `groups`) are kept on each feature.
