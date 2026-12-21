# Authentication design

This page records how Open Geo Service authenticates callers and decides what they may do, and why.
To set it up, see [Authentication](authentication.md).

## Status

| Step | Status |
| --- | --- |
| 1. Principals and tiers, the route table, the middleware, named tokens, the openEO basic exchange, and owners on jobs and stored process graphs | Delivered |
| 2. Web interface sign-in with a session cookie and an origin check on its writes | Delivered |
| 3. Optional gating of reads, advertised in STAC | Delivered |
| 4. OIDC sign-in and per-person ownership | Delivered |
| 5. Operator grants for people, then per-principal job limits | Delivered |
| 6. Per-dataset access: restricted reads and private results | Delivered |
| 6. Per-dataset access: bucket credentials for readers (`read_role`) | Delivered |
| 6. Per-dataset access: signed links | Design |
| 7. DHIS2 routes, for the operations the first DHIS2 app names | Design |

Each step ships on its own and is useful alone; no later step redoes an earlier one.

## The principle

Open Geo Service is a resource server, not an identity provider. It never stores a password.
Identity comes from outside: named tokens for machine clients, an OIDC provider for people, and,
when a DHIS2 app needs it, a trusted DHIS2 route. Authorization, ownership and audit stay inside
Open Geo Service, decided once, in one middleware, over one table of routes.

Authentication stays optional, so a laptop runs without it. With it off, every request runs as
`anonymous`, which only labels records.

## Principals and tiers

Identity and permission are separate. A **principal** says who is calling; a **tier** says what
that principal may do. Every principal is granted exactly one tier.

| Caller | Credential | Principal id |
| --- | --- | --- |
| Anyone | none | `anonymous` |
| Machine client: a delivery client, a script, a cron job | a named static token | `token:<id>` |
| Person, in the web interface or an openEO client | an OIDC token, or a session after sign-in | `oidc:<issuer>#<subject>` |
| App inside DHIS2, when one needs it (design) | a DHIS2 route's secret | `route:<id>` |
| The scheduler and pipeline runner | none; they run inside Open Geo Service | `service:scheduler`, `service:pipeline-runner` |

Usernames and email addresses are never principal ids: they change, and they are not unique
across providers. The OIDC id is opaque to callers; Chap should agree on the same form before
either service stores OIDC owners.

Every method and path belongs to exactly one tier, listed in one table in the code
(`auth/route_table.py`). The table fails closed: a route the application serves that the table
does not list gets the operator tier, and a test over every route the application serves fails
until it is listed. The test covers routes left out of the OpenAPI document, such as the pipeline
form's lookups.

The tiers are the only access policy. A reader server (`role: reader`) refuses writes after the
tier check, but that is the server's role, not an access policy, and it never changes a route's
tier.

A batch job whose `save_result` names a `dataset_id` writes into a managed dataset and publishes
it, so it needs the operator tier like ingestion does. The route table cannot see an option inside
the job body, so the managed write checks the job owner's tier.

A stored workflow cannot take the id of a built-in or plugin workflow unless an operator stores
it. Such a workflow then replaces the built-in for operators and for the pipelines that run it;
other callers still reach the built-in.

## Where it is enforced

One ASGI middleware decides every request before the application reads the request body. It
finds the credential, resolves the principal, compares the principal's tier with the route's, and
on a reader refuses what only the writer does. Routes never check credentials themselves.

A middleware is used rather than a FastAPI dependency because a dependency runs after the body
has been read: an unauthenticated client could upload a large payload before its `401`, and a route
added later would be unprotected unless someone remembered the dependency. The middleware sits
inside CORS, so a `401` or `403` still carries the headers a browser needs to read it, and it lets
`OPTIONS` preflights through.

Checks that depend on who owns a record, such as deleting a job, run in the service layer.

## Named tokens

Secrets are compared in constant time and never logged. The principal appears in audit records and
in structured request logs, and repeated authentication failures are logged at a limited rate.

openEO clients use `GET /credentials/basic`, with the token id as the username and the secret as
the password. Open Geo Service checks the pair and returns the same secret as `access_token`; it
mints no second token and keeps no session. The client then sends
`Authorization: Bearer basic//<secret>`, which maps to the same `token:<id>` principal as a bare
`Bearer <secret>`. The openEO Python client and Web Editor work unchanged.

Named tokens are permanent: they remain the credential for machine clients beside OIDC.

## The web interface

A browser cannot add a bearer header to the pages it opens, so the web interface has a sign-in
page. It takes a token once and sets a session cookie marked `HttpOnly`, `Secure` and
`SameSite=Lax` that holds a random session id. An expired or unknown cookie counts as no credential
and is cleared, rather than refused, so it cannot lock the browser out of the pages.

A write made with the cookie must come from the instance's own pages: its `Origin` (scheme, host
and port) must be the one the request addressed or `GEOSERVICE_BASE_URL`'s, or, without `Origin`,
`Sec-Fetch-Site` must say `same-origin`. The middleware checks this before reading the body, which
a CSRF token in the form would need. `GET /credentials/basic` answers only a `Basic` credential, so
a signed-in page cannot read the secret back. Cross-site cookies, which would need `SameSite=None`,
wait until a real client needs them.

The openEO Web Editor at `/openeo/` is served from the instance's own origin. Its settings script
(`/openeo/instance.js`) tells it whether the person is signed in, and it then sends
`Bearer session//`, which carries no secret and asks the instance to take the caller from the
session cookie. Without a live session that header is refused with `401`. Another site cannot send
the header together with the cookie, because the instance's CORS settings do not allow
credentials.

## OIDC

Open Geo Service validates each token's signature against the provider's published keys, with
the issuer, the audience, the expiry and the token type; it accepts JWT access tokens, not opaque
ones. In the web interface, the authorization code flow with PKCE, tied to the browser that started
it by a short-lived cookie, ends in the same session cookie as a token's sign-in.

A provider's role or authority claims grant nothing: the DHIS2 2.43 tokens tested carry none, and an
explicit `operators` list is the simplest rule an operator can check. The list is checked on every
request and whenever one of a person's batch jobs runs.

Signing out ends the provider's session (OpenID Connect RP-Initiated Logout): signing in here
started it, and left open, the next sign-in in the same browser goes through as the same person
without a password, which on a shared computer makes the next person the previous one.

| Deployment | Identity |
| --- | --- |
| Laptop | none; authentication off |
| Small team, scripts, delivery clients | named tokens |
| DHIS2 2.42 or later | DHIS2 as the OIDC provider, or a shared institutional provider |
| DHIS2 already behind a national provider | that provider directly |
| No DHIS2, or cloud | any OIDC provider |

DHIS2 is an identity source, never a dependency: Open Geo Service runs without DHIS2.

`/mcp` is an OAuth protected resource and accepts a token only for its own audience, which the
other routes do not accept, as the MCP specification requires. The tools call the API in-process
as the principal `/mcp` authenticated, not with the token, so the token stays where it was issued
for.

## Apps inside DHIS2 (design)

An app running inside DHIS2 could reach Open Geo Service through a
[DHIS2 route](https://docs.dhis2.org/en/develop/using-the-api/dhis-core-version-master/route.html)
(`/api/routes/{id}/run/**`) without a second login. The call stays on the DHIS2 origin, so it
needs no CORS setup, and Open Geo Service can stay on an internal network.

A route is not the general way into Open Geo Service:

- **Methods.** From 2.41, `GET`, `POST`, `PUT`, `PATCH`, `DELETE` and `HEAD`; 2.40 only `GET`
  and `POST`.
- **Timeouts.** A call fails when the upstream sends nothing for 5 seconds, or at most 60 with the
  route's `responseTimeoutSeconds` (from 2.40.10 and 2.41.6). The limit applies to every pause in
  the response, the body included, and a transfer is capped at 5 minutes. Synchronous sync, large
  `POST /result` requests, most of openEO and data delivery cannot be assumed to work through it.
- **Range requests.** `Range`, `Content-Range`, `Accept-Ranges` and `Content-Length` pass through
  from 2.42.8, 2.43.4 and 2.44.0. Earlier patches on those branches, and all of 2.41 and 2.40,
  return the whole file with status 200 and no size, which the Zarr, PMTiles, GeoParquet and
  Icechunk readers in the map clients cannot use.
- **Query strings.** Versions before 2.41.12, 2.42.8, 2.43.4 and 2.44.0 decode the query string
  before forwarding it, so an encoded `+`, `&` or `#` in a value changes the request.
- **Cost.** Each call holds a DHIS2 request thread until Open Geo Service answers, and writes an
  audit entry in DHIS2. A map view reads tens to hundreds of tiles or chunks.

So tiles and chunks are read directly from Open Geo Service unless a deployment runs a version
with the range fix and has measured the load. Route support will be built when the first DHIS2
app names the operations it needs, and scoped to those operations. Until then, a deployment that
only DHIS2 calls can keep Open Geo Service on the internal network, as Chap does.

When it is built:

- The route adds a secret header through its `api-headers` authentication, and a custom DHIS2
  authority controls who may run it.
- The secret identifies the principal `route:<id>`, whose tier is set in Open Geo Service.
- DHIS2 sets `X-Forwarded-User` to the signed-in user and drops one sent by the client. Open Geo
  Service records it as the acting person for audit, but only after the secret matches: on its
  own the header is trivially forged and is ignored.
- Records created through a route belong to `route:<id>`, never to the forwarded username.
- Links in STAC documents and dataset responses must lead back through the route. They are
  absolute URLs, and DHIS2 sends no `X-Forwarded-Prefix`, so either Open Geo Service emits links
  relative to the request path or the app rewrites the base URL.

## Ownership and audit

Batch jobs and stored process graphs record the principal that created them. Listing, reading
and changing them is limited to the owner unless the caller has the operator tier, and so is
running a stored process graph by id; another principal's records are answered `404`, as if they
did not exist. A job's result files follow the same rule. Pipeline runs and derived datasets,
which no client starts, can run every stored process graph. Records stored while authentication
was off have no owner, and only operators reach them.

Pipeline runs, delivery records and dataset updates are reached only with the operator tier, so
ownership does not limit them. A run records who started it, as `started_by`: the caller of a run
by hand or a retry, or `service:pipeline-runner` for a dataset update. A person who starts a run is
recorded by name too, as `started_by_name`, which the runs table shows. The scheduler and the
pipeline runner act as service principals, so an unattended delivery is as attributable as one
started by hand.

## Private data

One check, `refusal` in `ingestions/access.py`, a function of the caller and a dataset id, decides
every read, so a proxy's check endpoint or the bucket credential issuer can ask it too. It is asked
of the reader of the work being done:

- a request is read as its caller: every route that names a dataset in its path (`/datasets`,
  `/features`, `/tables`, openEO `/collections`), the dataset's folder under `/stac`,
  `load_collection` and `load_features`, and MCP, whose tools call those routes. The openEO
  `/collections` listing leaves out what the caller may not read, since an openEO collection has no
  id-and-title form. An ingestion or sync job's details (`/ingestions/jobs/{id}`) are checked
  against the dataset it writes;
- a batch job is read as its owner, with the owner's current grants, so a job recovered after its
  owner lost access can no longer read the dataset;
- the instance's own work (the scheduler, the pipeline runner, the catalog writer) reads everything.

A result keeps the restrictions of the data it was made from, as they are now. A job notes every
dataset it loads (`load_collection`, `load_features`), and its results are served only to a caller
who may read every one of them under their current policies, so restricting an input later, or
removing a reader, withdraws the results already held. Carrying such data to others is refused
while any input is restricted, for operators too (`refuse_carrying`): publishing a result to a
dataset, rendering an export, delivering a saved export, and a pipeline's dry run, which stops
before rendering, so the destination receives nothing. A stored dry run records what it loaded,
failed or not, and shows more than whether it passed (its values, periods, sample, destination
report and error message) only to who may read every one of them. A job or dry run that recorded
no inputs is held to every restricted dataset. Delivery of restricted data to an outside system
comes with the first one that needs it, with a decision per pipeline and connection, and an
output's readers no wider than its inputs'.

The written catalog stays one set of files for every reader. A restricted dataset's `child` link,
a `derived_from` or `source_for` link to it from another collection, and its collection's links
and assets carry `auth:refs`, and every README that names it says it is restricted.

A restriction would admit everyone while authentication is off, since every caller then has the
operator tier, and would admit no one with authentication on through `enabled` alone. So setting
one needs a token or OIDC provider. A reader started before the writer has set up the state
database starts, and answers `503` until it can read the restrictions; if it then finds some with
no token or OIDC provider configured, it answers `503` to every read that consults them, and
`GET /ready` fails.

On a bucket with `read_role`, a reader gets temporary credentials for the dataset's folder, after
the same check, and reads it from the bucket with GDAL or boto3
([In an S3 bucket](../reference/data-folder-layout.md#in-an-s3-bucket)).

**Signed links (design).** Signed links, for browser map readers outside the web interface, would
work in QGIS, Python and browser readers alike, where a cookie serves only the web interface: a
Zarr store gets one signed path prefix, carried in the path because Zarr clients build chunk URLs
by appending to the store path and drop a query string, and PMTiles, GeoParquet and thumbnails get
short-lived signed URLs. Until then, a reader that cannot send a header cannot load a gated or
restricted dataset's assets.

## Limits (design)

Per-principal job limits are delivered ([Limits](authentication.md#limits)). The design also calls
for a size limit on `POST /result`, limits for anonymous callers, and a rate limit on ingestion.

## Open questions

- Whether a provider's role or authority claims should grant the operator tier too, once a
  deployment's provider carries them.
- Which DHIS2 versions the target countries run.
- Whether a DHIS2 app should read tiles and chunks through a route once it runs a version with
  the range fix, or keep reading them directly.
- Whether any kind of deployment should gate reads by default.
