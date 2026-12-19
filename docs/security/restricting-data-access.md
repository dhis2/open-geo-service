# Restricting data access

This page is for the operator of an instance that holds data not everyone may read. An instance
can gate every read behind sign-in, or restrict single datasets to named readers. Both need a way
to sign in, set up as in [Authentication](authentication.md).

## Gating reads

A private instance can gate reads too:

```yaml
authentication:
  require_for_read: true
  tokens: [...]
```

Then every read (the pages, STAC, Zarr, Icechunk, GeoParquet, PMTiles, thumbnails, `/datasets`,
`/features`, `/processes`) needs a token of either tier, and a signed-out browser is sent to the
sign-in page. What a client needs to find out how to sign in stays public: openEO capabilities at
`GET /` with `Accept: application/json`, `/.well-known/openeo`, `/credentials/*`, the API
reference, `/health`, `/ready`, `/me`, `/account` and sign-in itself. Open Geo Service refuses to
start with `require_for_read` and neither a token nor a provider.

Every response while reads are gated, and every response to a signed-in caller, is marked
`Cache-Control: private`, so a caching proxy in front does not serve one caller's answer to
another.

**Reading from other tools.** The STAC catalog and collections declare how to sign in with the
STAC Authentication extension: `bearer`, `basic` when tokens are configured, and an
`openIdConnect` scheme for each OIDC provider. A client may send `Basic` with the token id as the
username and the secret as the password, which is what QGIS, GDAL (`GDAL_HTTP_USERPWD`) and STAC
Browser can send. A reader that cannot send a header at all cannot load the Zarr, PMTiles and
GeoParquet assets of a gated instance. The web interface and its map viewer read with the session
cookie.

**STAC Browser** does not offer a sign-in from the catalog's schemes, so deploy it with one in
`authConfig`: `{type: "http", scheme: "basic"}` for tokens, or, for people, the provider's scheme
as the catalog declares it:

```js
historyMode: 'history',  // STAC Browser's OpenID Connect sign-in needs it
authConfig: {
  type: 'openIdConnect',
  openIdConnectUrl: 'https://id.example.org/realms/ogs/.well-known/openid-configuration',
  oidcConfig: {client_id: 'stac-browser'},  // its default
},
```

Register that client at the provider as a public client with PKCE and the redirect URI
`<STAC Browser base URL>/auth`, the base URL including any path STAC Browser is served under
(`https://example.org/browser/auth`). Then have its access tokens accepted. With Keycloak, give
the client an audience mapper that adds this instance's `client_id`. Otherwise, list every
accepted audience: an explicit `audience` replaces the default of `client_id` and
`openeo_client_id`, so leaving one out refuses its tokens.

```yaml
      audience: [open-geo-service, openeo, stac-browser]
```

STAC Browser 3.3.4 then signs in through the provider and sends the access token as `Bearer`. Its
catalog page loads thumbnails as plain images, which carry no credential, so they stay blank; a
collection's own page shows its thumbnail. A STAC Browser on the instance's own origin sends the
session cookie instead.

## Private data

An operator can restrict any dataset, a raster, a feature collection or a table, to named readers.
Set it before the first ingestion, so no version is ever public:

```bash
curl -X PUT https://geoservice.example.org/datasets/facility_cases/access \
  -H "Authorization: Bearer $OPERATOR_TOKEN" -H "Content-Type: application/json" \
  -d '{"mode": "restricted", "readers": ["oidc:https://dhis2.example.org/#jane", "token:delivery"]}'
```

- **Readers** are the ids `GET /me` reports. Operators always read the dataset. An empty list leaves
  it to operators; `{"mode": "unrestricted"}` lifts the restriction, and `GET /datasets/{id}/access`
  shows it. Remove a reader when their account is removed or renamed: for DHIS2 the id ends in the
  username, so a new account that later takes the same username would otherwise read the dataset.
- **Everyone else** sees its id and title, in the catalog and in the `restricted` list of
  `/datasets` and `/features`, and gets `401` or `403` for everything else. So do not put anything
  sensitive in a restricted dataset's id or title.
- **It belongs to the dataset id**, so every version, sync and republish keeps it. It is kept in
  the state database (`state.sqlite3`), beside the records. With reads gated for the whole
  instance, a restriction narrows them further for one dataset.
- **Results keep the restriction.** Results computed from a restricted dataset are held to its
  readers, as they are now, including results made before it was restricted. They cannot be
  published to another dataset, or delivered through an export or a pipeline, for operators
  either. So a derived dataset whose `produced_by` recipe loads a restricted dataset fails on every
  sync, even when it is restricted to the same readers.
- **It does not take back what was published.** A derived dataset or profile published before
  the restriction keeps its values and readers; a profile is rebuilt without them. Restrict or
  delete that dataset too when its values must not be read.
- **It needs a way to sign in.** A restriction is refused without a token or OIDC provider for its
  readers, and an instance with restricted datasets will not start without one.
- **Serve `catalog/` only through Open Geo Service** while any dataset is restricted, never from a
  static host or bucket, which would serve its files to anyone. With `catalog/` in an S3 bucket,
  keep the bucket private and its credentials with the writer alone: anyone who can read the
  bucket reads a restricted dataset's files past these checks. Public reads from a bucket leave
  restricted datasets out; with `read_role`, a restricted dataset's readers get temporary
  credentials for its folder alone ([Run on an S3 bucket](../setup/s3-bucket.md#reads-of-what-needs-sign-in)).

The written catalog lists every published dataset, restricted ones included: a restricted one is
marked with the STAC Authentication extension, and its folder is served through the check only.

To copy the restrictions out of the state database, as a backup, run
`python -m open_geo_service.restrictions export restrictions.json`; `restore` puts a copy back
before the writer starts.
