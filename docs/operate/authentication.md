# Authentication

This page is for the operator of an instance that people other than the operator can reach. It
explains how to turn on sign-in, give machine clients and people credentials, gate reads, restrict
a dataset to named readers, and what limits apply. How it is designed, and what is still to come,
is in [Authentication design](../reference/authentication-design.md).

Open Geo Service never stores a password. Identity comes from outside: named tokens for machine
clients, and an OpenID Connect (OIDC) provider for people. What a caller may do is decided inside
Open Geo Service.

## Turning it on

Authentication is off by default, which is right for a laptop: no credential is checked and every
caller may do everything. It is on when at least one token or OIDC provider is listed in the
`authentication` block of `geoservice.yaml`, or with `enabled: true` in the block.

With authentication on, every route belongs to one of three tiers, and each caller is granted one:

| Tier | Covers |
| --- | --- |
| public | STAC, Zarr and Icechunk reads, PMTiles, thumbnails, `GET /datasets`, data sources, features, processes, workflows (`GET /process_graphs`), openEO capabilities, `/credentials/*`, the HTML pages, the API reference |
| authenticated | `POST /result`, batch jobs (`POST /jobs`, starting, listing and deleting them), storing and deleting workflows (`PUT` and `DELETE /process_graphs`) |
| operator | ingestion, sync, feature refresh, schedules, pipelines, export delivery, and a batch job that publishes to a dataset (`save_result` with a `dataset_id`) |

A caller without a valid credential gets the public tier. A missing or invalid credential is
answered `401`, a caller without the tier `403`. A route the table does not list, such as a new
plugin route, gets the operator tier.

A public instance that hands out no credentials turns authentication on without any:

```yaml
authentication:
  enabled: true
```

Anyone can then browse the catalog, the data and the map, and nothing can be changed or
computed, through MCP either. `POST /result` stays at the authenticated tier, as it is the
costliest route. Add a token or provider for the operators and for those who compute, such as a
token with the `authenticated` tier for each organisation using the openEO Web Editor.

On a [reader](instance-guide.md#a-reader-beside-the-writer), the tiers are the same; after the
check, the reader answers every route above public with `503`, except `POST /result`.

## Machine clients: named tokens

Give each machine client its own token, with its secret in an environment variable:

```yaml
authentication:
  tokens:
    - id: delivery
      token_env: GEOSERVICE_DELIVERY_TOKEN
      tier: operator
    - id: analyst-notebook
      token_env: GEOSERVICE_NOTEBOOK_TOKEN
      tier: authenticated
```

Open Geo Service refuses to start when a variable is unset, a secret is shorter than 32
characters, or an id or secret repeats; `openssl rand -hex 32` makes a suitable secret. The block
does not take `${...}` interpolation. The token id is not secret: it is written to every record the
client creates, so two clients are told apart in job and delivery history. Secrets are never
logged.

A client sends the secret as `Authorization: Bearer <secret>`. An openEO client signs in with the
token id as the username and the secret as the password:

```python
connection = openeo.connect("https://geoservice.example.org").authenticate_basic("analyst-notebook", secret)
```

`GET /me` reports who a request ran as, and `GET /account` what the caller may do. Each token sees
and changes only the batch jobs and stored process graphs it created; an `operator` token reaches
all of them. A workflow stored through the API is listed only to its owner and to operators;
built-in and plugin workflows are visible to everyone.

## The web interface

**Sign in** in the header takes a token and opens a session, held in a cookie that carries a
random id, never the secret. The session lasts 8 hours, until **Sign out**, until its token is
removed or given a new secret, or until the instance restarts, since sessions are kept in memory.
Signed out, or signed in with an `authenticated` token, the pages stay readable and their forms say
they need an operator's sign-in.

Sign-in is offered only over HTTPS or on `localhost`, so a token is never sent in clear; over
plain HTTP from another machine the page says so instead of showing the form. A write made with the
cookie must come from the instance's own pages. Behind a proxy that terminates TLS or rewrites the
`Host` header, set `GEOSERVICE_BASE_URL` to the public origin, so the pages' origin is recognised;
without it, sign-in is refused as coming from another site.

The cookie serves only the web interface on the instance's own origin. A browser app on another
origin sends a bearer token.

The openEO Web Editor at `/openeo/` signs in through the same session: someone signed in to the web
interface opens the editor signed in, and sign-out ends what the editor may do at once, though it
shows the person as signed in until the page is reloaded. Someone not signed in opens it as a
guest, who can browse collections and processes; its Login leads to the instance's sign-in page and
its Logout is the instance's sign-out.

## People: OIDC

People can sign in with an account they already have, through an OIDC provider: DHIS2 2.42 or
later, Keycloak, Microsoft Entra ID, or any other that speaks OpenID Connect. A directory such as
LDAP or Active Directory is reached through a provider in front of it (Keycloak, ADFS, Entra ID);
Open Geo Service never talks to it directly.

```yaml
authentication:
  oidc:
    - id: dhis2
      title: DHIS2
      issuer: https://dhis2.example.org/          # exactly as the provider's discovery document gives it
      client_id: open-geo-service
      client_secret_env: GEOSERVICE_OIDC_SECRET   # omit for a public client; PKCE is always used
      access_tokens: dhis2                        # rfc9068 (the default), keycloak or dhis2
      scopes: [openid, profile]                   # optional; shown with its default
      openeo_client_id: openeo                    # optional: the client openEO clients sign in with
      openeo_grant_types: [authorization_code+pkce, refresh_token]
      operators: [admin, jane]                    # optional: subjects granted the operator tier
      sign_out_url: https://dhis2.example.org/dhis-web-commons-security/logout.action  # optional, see below
      mcp_audience: [open-geo-service-mcp]        # optional: the audience /mcp accepts, see below
```

Register `<public base URL>/sign-in/oidc/<id>/callback` as the client's sign-in redirect URI.
For a provider that supports OIDC logout, also register `<public base URL>/` as the post-logout
redirect URI. Include any deployment prefix in the public base URL. **Sign in** then offers *Sign
in with DHIS2*, and the person comes back signed in for the same 8 hours as with a token.

**Tiers.** People who sign in get the authenticated tier. Subjects listed in `operators` get the
operator tier, in the web interface, with a bearer token and in their batch jobs. A provider's role
or authority claims grant nothing. `GET /me` returns a display name and a user ID of the form
`oidc:<issuer>#<subject>`; for `operators`, use the part after `#`, which is the username on DHIS2.
The list is read at startup, so a change takes effect at the next restart. Remove a person from
`operators` when their account is removed or renamed: for DHIS2 the subject is the username, so a
new account that later takes the same username would otherwise be an operator. Their batch jobs
and stored process graphs are theirs and the operators', as a token's are.

**Scopes.** `scopes` sets what Open Geo Service requests at browser sign-in and advertises to
openEO clients. Include `openid` in any explicit list and register the requested scopes on both
clients at the provider. Request `email` only if the integration needs it: some DHIS2 versions fail
to issue a token when `email` is requested for a user without an email address.

**Tokens from programs.** Programs send the provider's access token as `Authorization: Bearer
<token>`, or, from an openEO client, as `Bearer oidc/<id>/<token>`. Open Geo Service accepts a JWT
signed with the provider's published keys, from its issuer exactly, not expired, with a subject,
and issued to an accepted audience: the `audience` list when it is given, otherwise `client_id`
and `openeo_client_id`. A token for any other application of the same provider is refused, and so
is an ID token. What marks an access token apart differs by provider, so `access_tokens` names the
rule:

| `access_tokens` | Access token | For |
| --- | --- | --- |
| `rfc9068` (default) | header `typ` is `at+jwt` or `application/at+jwt`, with the claims RFC 9068 requires | a provider issuing RFC 9068 access tokens |
| `keycloak` | the claim `typ` is `Bearer` (an ID token's is `ID`) | Keycloak |
| `dhis2` | carries `scope` and no `azp` or `nonce` (an ID token carries `azp` and no `scope`) | DHIS2 2.43 |

An OIDC token whose provider cannot be reached to check it is answered `503`, so a client keeps the
token and retries.

**openEO clients.** `GET /credentials/oidc` lists the providers. With `openeo_client_id` set to a
public client registered for openEO clients, and `openeo_grant_types` to the flows it allows, an
openEO client signs in without a client id of its own. Which flow depends on the provider: with
DHIS2, call `connection.authenticate_oidc_authorization_code(provider_id="dhis2")`, and register
the exact loopback redirect the client listens on, for example `http://localhost:8765/callback`
with `server_address=("localhost", 8765)`. The generic `authenticate_oidc()` falls back to the
device flow, which DHIS2 does not offer.

**Sign-out.** Signing out ends the provider's session too, so the next person on a shared computer
is not signed in as the previous one. Sign-out sends the browser to the provider's advertised
logout endpoint with the ID token from sign-in, using the provider the person signed in through. A
provider's `sign_out_url` replaces the advertised endpoint; the browser goes to it as written,
without the ID token. A provider with neither keeps its session. Ending the provider session also
signs the person out in their other tabs on that provider.

### DHIS2 as the provider

DHIS2 2.43, checked on a local instance (an Open Geo Service browser session and the openEO
client's bearer token give the same DHIS2 user the same id):

- In `dhis.conf`, set `server.base.url` to its public address, `oauth2.server.enabled = on`, and a
  persistent signing key through `oauth2.server.jwt.keystore.path`, `.password`, `.alias` and
  `.key-password` (a PKCS12 file made with `keytool -genkeypair -keyalg RSA`). Without a
  persistent key, every restart invalidates the tokens it issued.
- Register two clients at `POST /api/oAuth2Clients`, both with `clientAuthenticationMethods: none`,
  `authorizationGrantTypes: authorization_code,refresh_token` and `scopes: openid,profile`:
  `open-geo-service` with the redirect URI above, and `openeo` with the openEO client's loopback
  redirect. DHIS2 asks each person to consent the first time. For `/mcp`, register a third,
  `open-geo-service-mcp`, with the MCP client's loopback redirect, and list it in `mcp_audience`.
  DHIS2 2.43 refuses to register a client for an MCP client that asks it to, so each MCP client is
  given this client's id.
- Its issuer ends in a slash (`https://dhis2.example.org/`), the subject is the username, and a
  token carries the client it was issued to as its audience.
- DHIS2 2.43 allows only `authorization_code` and `refresh_token` on a client, so it has no device
  flow: a script or headless openEO client keeps using a named token.
- DHIS2 2.43.2 advertises `/connect/logout`, but it answers 400 and keeps the session, even with
  the post-logout redirect URI registered (`postLogoutRedirectUris` on the client). So set
  `sign_out_url` to `<DHIS2 address>/dhis-web-commons-security/logout.action`. That ends the DHIS2
  session and shows DHIS2's sign-in page rather than returning to Open Geo Service
  ([DHIS2-22635](https://dhis2.atlassian.net/browse/DHIS2-22635)).

Signing in through DHIS2 never implies the right to operate the service: the operator tier comes
only from the provider's `operators` list.

### MCP clients

`/mcp` accepts a provider's token only when its audience is in `mcp_audience`, and the other routes
never do, so an AI assistant's token reaches no more than the MCP tools. Startup refuses an
`mcp_audience` the other routes accept too, such as `client_id`. Without `mcp_audience` the
provider signs no one in to `/mcp`. List `<public base URL>/mcp` for a provider that issues tokens
for the resource a client asks for (RFC 8707). DHIS2 2.43 ignores that request and gives a token its
client as audience, so register a client for MCP clients there and list its id.

`/mcp` publishes metadata naming the providers that issue tokens for it (RFC 9728), and a `401`
from it points there, so an MCP client finds where to sign in. Setup for a client is in
[AI assistants (MCP)](mcp.md#sign-in).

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
- **It needs a way to sign in.** A restriction is refused without a token or OIDC provider for its
  readers, and an instance with restricted datasets will not start without one.
- **Serve `catalog/` only through Open Geo Service** while any dataset is restricted, never from a
  static host or bucket, which would serve its files to anyone. With `catalog/` in an S3 bucket,
  keep the bucket private and its credentials with the writer alone: anyone who can read the
  bucket reads a restricted dataset's files past these checks. Public reads from a bucket leave
  restricted datasets out ([Run on an S3 bucket](s3-bucket.md)).

The written catalog lists every published dataset, restricted ones included: a restricted one is
marked with the STAC Authentication extension, and its folder is served through the check only.

To copy the restrictions out of the state database, as a backup, run
`python -m open_geo_service.restrictions export restrictions.json`; `restore` puts a copy back
before the writer starts.

## Limits

Authentication alone does not protect a shared server. A caller may have at most
`GEOSERVICE_MAX_JOBS_PER_PRINCIPAL` batch jobs queued or running, a retry's wait included (by
default `GEOSERVICE_MAX_CONCURRENT_JOBS`, as many as an instance runs at once), so one caller can
fill an idle instance but not queue work ahead of everyone else. A start over the cap is answered
`429` with the openEO code `JobLimitReached`, and the job stays as it was, to start again once one
of the others has finished. Operators are held to it too. Jobs that pipelines and derived datasets
start are not counted, and nothing is capped while authentication is off. `POST /result` has no
size limit yet, which is why it needs the authenticated tier. See
[Compute limits](instance-guide.md#compute-limits) for the instance-wide settings.
