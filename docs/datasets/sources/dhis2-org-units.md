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
published as the collection's `via` link. `level` and `parent` select the organisation units as
DHIS2's own queries do: `level: 2` for every unit at level 2, `parent: <UID>` for the units under
one parent, or both. With neither, DHIS2 returns level 1. `description` and the first `providers` entry are what the Datasets page shows
under the collection's name; both are optional.

**3. Fetch it** with **Fetch** on the data source page, or `POST /features/districts/refresh` (add
`Prefer: respond-async` to run it as a background job). Fetch again when the hierarchy changes in
DHIS2.

**What it checks.** DHIS2 leaves out organisation units that have no geometry. The provider counts
them with a second request and logs how many were skipped, naming a few, so a gap is visible
rather than silent; if none of the selected units has a geometry, the fetch fails. A unit with no
UID, or the same UID twice, is refused with its name. The other DHIS2 properties (`code`, `name`,
`level`, `parent`, `parentGraph`, `groups`) are kept on each feature.
