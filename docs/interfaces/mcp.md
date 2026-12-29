# AI assistants (MCP)

An instance can serve an [MCP](https://modelcontextprotocol.io) endpoint at `/mcp`, so an AI assistant can answer questions about its data, such as *"What was the rainfall in Bo District from May to August?"*, without the user knowing the API or writing a process graph.

MCP is an open standard. Any MCP client works: Claude, ChatGPT, GitHub Copilot, Gemini CLI, code editors, or a model running locally. The assistant chooses the dataset and the area; the instance computes every value, and each result includes the openEO process graph that produced it, so an answer can be checked and reproduced without the assistant.

This is a first version, off by default. The endpoint will be updated as Open Geo Service develops: tools, their arguments and their results may change between releases, so check them again after an upgrade rather than relying on today's shape.

## Enable it

Add to `geoservice.yaml`:

```yaml
mcp: true
```

Restart the instance after changing it. It works on a [reader](../setup/instance-guide.md#a-reader-beside-the-writer): every tool only reads.

## Connect an assistant

Give the client the instance's `/mcp` address:

- **A client on the same computer** (Claude Code, an editor, a local model) can use `http://localhost:<port>/mcp`. With Claude Code:

    ```bash
    claude mcp add --transport http geoservice http://localhost:9000/mcp
    ```

- **A cloud client** (claude.ai, ChatGPT) connects from the provider's servers, not from your computer, so it needs the instance at a public HTTPS address. An instance on a laptop needs a tunnel or a hosted deployment for these.

## Sign in

`/mcp` is public. With [authentication](../security/authentication.md) on, each tool runs as the caller, so `get_timeseries` and `get_zonal_statistics`, which compute through `POST /result`, need the authenticated tier, and with reads gated, every tool does.

A client can send a [named token](../security/authentication.md#machine-clients-named-tokens) as `Authorization: Bearer <secret>`. A person signs in through an OIDC provider whose `mcp_audience` is set. On an instance that gates reads, a client that calls without a token is refused with a pointer to `/.well-known/oauth-protected-resource/mcp`, which names the providers, and signs in there. Where reads are public, `/mcp` answers without signing in, so sign the client in from the start.

A token the provider issued for `/mcp` is accepted there and nowhere else, and the tools call the API as its holder without passing it on.

### Sign in with DHIS2 from Claude Code

DHIS2 2.43 lets no MCP client register itself, so the client gets the id of one registered for it. The steps below use a DHIS2 at `https://dhis2.example.org` and an instance at `https://geo.example.org`; on a laptop, use their `http://localhost` addresses.

1. **Register a client for MCP clients in DHIS2**, beside the instance's own client (see [DHIS2 as the provider](../security/authentication.md#dhis2-as-the-provider)). Its redirect URI is the loopback address Claude Code listens on; pick a free port:

    ```bash
    curl -u admin -H 'Content-Type: application/json' https://dhis2.example.org/api/oAuth2Clients -d '{
      "name": "Open Geo Service MCP", "clientId": "open-geo-service-mcp",
      "clientAuthenticationMethods": "none",
      "authorizationGrantTypes": "authorization_code,refresh_token",
      "redirectUris": "http://localhost:8767/callback", "scopes": "openid,profile"}'
    ```

2. **Turn MCP on and accept that client's tokens on `/mcp`.** In `geoservice.yaml`, `mcp` sits at the top level and `mcp_audience` on the provider:

    ```yaml
    mcp: true
    authentication:
      oidc:
        - id: dhis2
          # issuer, client_id and the rest as before
          mcp_audience: [open-geo-service-mcp]
    ```

    Restart the instance. On an instance that gates reads, a call without a token now names where to sign in:

    ```bash
    curl -i -X POST https://geo.example.org/mcp -H 'Content-Type: application/json' -d '{}'
    # 401, with: www-authenticate: Bearer resource_metadata="https://geo.example.org/.well-known/oauth-protected-resource/mcp"
    ```

3. **Add the server to Claude Code** with the client id and the port of its redirect URI:

    ```bash
    claude mcp add --transport http --client-id open-geo-service-mcp --callback-port 8767 \
      geoservice https://geo.example.org/mcp
    ```

    Without `--scope user` the server is added for the current directory only, so run the next steps from the same one.

4. **Sign in** from a terminal:

    ```bash
    claude mcp login geoservice
    ```

    The browser opens DHIS2's sign-in page. Sign in, and approve the consent page DHIS2 shows the first time. The browser then says the sign-in is done. The Claude Code extension for VS Code and other editors only checks the connection when it starts, so sign in from a terminal there too (the editor's own terminal works), then reconnect the server or reload the window.

5. **Check and use it.** `claude mcp get geoservice` shows `Connected`. In a new Claude Code session, ask a question such as *"What was the mean rainfall per district in June 2024?"*. Claude Code asks before each tool call, and the values come back with the process graph that computed them.

Claude Code renews the token with the refresh token DHIS2 issued. Once that expires too, `/mcp` refuses the client again; run `claude mcp login geoservice` again. `claude mcp logout geoservice` signs Claude Code out.

If the sign-in fails:

| What you see | Cause |
|---|---|
| DHIS2 shows an error instead of its sign-in page | The redirect URI does not match: `--callback-port` must be the port registered on the DHIS2 client |
| `OAuth callback port 8767 is already in use` | An earlier `claude mcp login` is still waiting; stop it, or end it with Ctrl+C |
| `Needs authentication` after signing in | The DHIS2 client is not in `mcp_audience`, or the instance was not restarted after adding it |
| `error: missing required argument 'commandOrUrl'` | The URL after the server name is missing |
| `No MCP server named "geoservice"` | Claude Code runs in another directory than the one the server was added in; change to it, or add the server with `--scope user` |

## What it offers

| Tool | What it does |
|---|---|
| `list_datasets` | The published datasets: rasters with their variable, unit and time range, and area collections |
| `list_areas` | The areas in an area collection (districts, org units), by name and id, optionally narrowed by part of a name |
| `get_timeseries` | Values of a raster at one location over time: the grid cell the point falls in, or the cell to its north-east for a point on a cell edge |
| `get_zonal_statistics` | A statistic (mean, sum, min, max or median) of a raster over each area, per period. Area-weighted |

The catalogue is also available as the resource `geoservice://catalogue`.

An assistant that can run code can also read a vector or table dataset without these tools: its GeoParquet is the `data` asset of its STAC collection, which DuckDB or GeoPandas reads over HTTP with no Open Geo Service route between. Each collection's `AGENTS.md` in the catalog shows the query, as [Portolan](https://www.portolan-sdi.org/blog/a-better-spatial-data-infrastructure) describes for agents. With reads gated, send the token with each request.

To answer a question about a place, the assistant lists the areas of a collection, picks one by name and passes its id to `get_zonal_statistics`. An instance needs an area collection for that, such as [Overture Maps divisions](../datasets/sources/overture-maps.md) or [DHIS2 org units](../datasets/sources/dhis2-org-units.md). Only a feature collection of polygons counts as one; collections holding points or lines are not listed yet.

Results are tables (`period`, `area_id`, `area_name`, `value`) with the unit, the process graph, and links to the dataset and to it in the instance's map viewer. `list_datasets` also says when each dataset was last updated. A result is limited to 2,000 rows, such as a daily series of three weeks over a hundred districts. A larger request is refused before it is computed, with a hint to narrow the period or the areas. A point or a few areas are computed over only the part of the raster they cover.
