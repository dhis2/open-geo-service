/** A line about each tag of the API, in the order the API page lists them; other tags follow. */
export const API_GROUP_NOTES: Record<string, string> = {
    Datasets: 'What this instance holds, and the metadata for each dataset.',
    'Data sources': 'What this instance can ingest, and whether each data source is ingestable.',
    Ingestions: 'Ingest from a data source into this instance, and follow the job it starts.',
    Sync: 'Bring an ingested dataset up to date, or ask what a sync would do.',
    Features: 'Feature collections as GeoParquet, and refreshing one from its data source.',
    Tables: 'Table datasets: their rows as JSON or CSV, and their Parquet files.',
    Zarr: 'The datasets themselves, as Zarr over HTTP for any Zarr-aware client.',
    Icechunk: 'The same stores for the Icechunk SDK, with version history.',
    STAC: 'Catalogue metadata for discovery, one collection per published dataset.',
    openEO: 'Process graphs: collections, processes, stored workflows, jobs and synchronous results.',
    Extent: 'The area this instance covers.',
    Schedules: 'Everything on the clock. Sync schedules, one per dataset, under /schedules/sync.',
    Automation: "How schedules, derived dataset recipes and pipelines connect, with each step's latest status.",
    Exports: 'Deliver an export to its destination, and follow the delivery job.',
    Pipelines: 'Run a reusable workflow over bound inputs and deliver its result: save, dry-run, run, pause.',
    System: "Health, version and the landing page's JSON form.",
}

/** The instance's other ways in, shown as cards above the endpoints. */
export const ENTRY_POINTS = [
    { title: 'STAC catalogue', path: '/stac/catalog.json', note: 'Browsable metadata for every published dataset' },
    { title: 'openEO capabilities', path: '/?f=json', note: 'What this backend supports, for an openEO client' },
    { title: 'openEO collections', path: '/collections', note: 'The datasets an openEO process graph can load' },
    { title: 'API documentation', path: '/docs', note: 'Interactive Swagger UI for every endpoint below' },
    {
        title: 'OpenAPI schema',
        path: '/openapi.json',
        note: 'The machine-readable description this page is built from',
    },
]
