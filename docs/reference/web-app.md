# The web app

The web interface (see [Using the web interface](../interfaces/web-interface.md)) is a React app that uses only the public API, built with the [DHIS2 UI](https://developers.dhis2.org/docs/ui/webcomponents) components. The server renders one page itself: the sign-in page, so a browser can sign in whether or not the app is built.

## How it is served

The app is at `/app/`: its pages (`/app/datasets/chirps3_precipitation_monthly`) and its files are served there (`system/app.py`). The API is everywhere else and answers JSON only; the app reads it as any client would (`GET /datasets/chirps3_precipitation_monthly`). A browser opening the instance's address (`/`) is sent on to `/app/`.

The Docker image and the published package include the app. With the instance started from a clone of the repository (`uv run geoservice serve`), build it once:

```bash
make build-app   # needs Node.js 22
```

Without a build, the API works as before and `/app/` says how to build the app. Node is needed only to build it: the Docker image builds it in a separate stage, and the published package ships it built.

## Running without it

An instance used only through its API can leave the app out in two ways:

- **No build.** Started from the repository without `make build-app`, `/app/` answers 503 and says how to build the app. Everything else is as with the app: `/` still sends a browser to `/app/`, and the sign-in page is served.
- **`app: false`** in `geoservice.yaml`, which also works for the Docker image. `/app/...`, `/map`, `/automation`, the sign-in page and the openEO editor at `/openeo/`, which signs in through it, answer 404, `/` answers a browser with the openEO capabilities as it answers any client, and with [reads gated](../setup/instance-guide.md#authentication) a request without a token is refused with 401 rather than sent to sign in, on the app's addresses too, since the token is checked before the route answers.

Neither removes an endpoint or a permission: the app is a client of the public API, so leaving it out is no security gain. Links to app pages that the API returns, such as the `href`s of the automation graph, stay as they are.

## Working on it

The source is in `app/`.

```bash
make run       # the instance, on :9000
make dev-app   # the app with live reload, at the address Vite prints, under /app/
```

Vite forwards every request outside `/app/` to the instance (`GEOSERVICE_API`, default `http://127.0.0.1:9000`), so the app reaches the API on its own origin, as it does when built. The browser sends the session cookie, so signing in on the instance's sign-in page signs in the app too.

```bash
make lint-app       # TypeScript, ESLint and Prettier
make test-app       # Vitest: pages rendered in jsdom against a stubbed API
make app-api-types  # after an API change: app/openapi.json and the app's types from it
```

CI runs all three checks and builds the app.

## Writing a page

The stack follows Chap's frontend, so components can move between the two: TypeScript, [TanStack Query](https://tanstack.com/query) for the API, react-router for the pages, `@dhis2/ui` for components, react-hook-form with zod for forms.

- **Files.** One folder per area under `src/pages/` (`datasets/`, `pipelines/`), holding its pages, their CSS modules, the query hooks only it uses, and its tests. Shared parts are in `src/components/` (page frame, actions gate, job progress), `src/api/` (client and shared hooks) and `src/format.ts`.
- **Reading published data.** Code that reads Open Geo Service's published catalog, rasters, tables and feature collections, and styles them for a map, belongs in the [JavaScript library](../interfaces/javascript.md) in `app/packages/open-geo-service/`, an npm workspace of the app, not in a page: the map and table viewers are built on it, and other apps can read the same way. It holds no React and calls no API route other than the catalog's files, so a viewer reads a dataset's file where its collection names it, not through an Open Geo Service route. Only what an app outside Open Geo Service needs is exported from it; code only a page uses stays in the page. The app reads the library's TypeScript source, through the `ogs-source` export condition; npm gets it compiled, with the version of the release it is published from.
- **The API.** `api.GET('/datasets/{dataset_id}', { params: { path: { dataset_id } } })` is typed from `app/openapi.json`. Wrap it in `unwrap()` inside a `useQuery`, so a refused request reaches the page as an error with the server's reason. After a route changes, run `make app-api-types`: a test fails while `app/openapi.json` is behind the API.
- **Only the public API.** A page shows what a route returns. When it needs something no route returns, add it to the API, with a test, rather than working it out in the browser from internals.
- **Actions.** Wrap forms in `<Actions action="ingest data here">`: it says why they are closed (a reader server, or sign in as an operator) from `GET /account`. Long work runs as a job (`Prefer: respond-async`), followed with `<JobProgress>`. After a change, invalidate the queries it affects.
- **Links.** `<Link to="/datasets/x">` for the app's pages, which the router puts under `/app/`; `instanceUrl('/stac/catalog.json')` for the rest of the instance: the openEO editor and sign-in, the API's JSON and files (thumbnails, downloads).
- **Tests.** `renderApp('/datasets', { ...FRAME, 'GET /datasets': {...} })` in `src/test/render.tsx` renders a page against a stubbed API and returns the requests it made. Drive the page as a person would, through its controls, and check what it shows and sends.

## How it fits

- **Only the public API.** Every page reads the routes any client can call; the header reads the instance's name from the STAC catalog's title, and who is signed in from `GET /account`. Anything the app does, a script can do.
- **Any deployment prefix.** The build uses relative paths. The server tells the page where the instance is mounted, so one build works at `/nepal/` too.
- **Offline.** Everything the app loads comes from the instance, except the map viewer's base map from openfreemap.org. Without it, the map viewer draws the datasets on a blank map.
- **DHIS2 UI without the app platform.** `@dhis2/ui` components work outside DHIS2. Its `HeaderBar` needs a DHIS2 server, so the header is the app's own. The app's own styles are CSS modules using the DHIS2 CSS variables (`--colors-grey900`, `--spacers-dp16`).
- **Package overrides.** `@dhis2/ui` 10 requires `styled-jsx` 4, which pins a `loader-utils` with security alerts, so `overrides` in `app/package.json` raises it to 1.4.2. Remove the override once `@dhis2/ui` allows `styled-jsx` 5 or later.
- **Size.** Each page is loaded when it is first opened; the first load is about 85 KB of JavaScript, gzipped.
- **Licences.** The build lists the licence of every package it bundles in `/app/licenses.md`. All are BSD-3-Clause, MIT, ISC, Apache-2.0 or CC0.
