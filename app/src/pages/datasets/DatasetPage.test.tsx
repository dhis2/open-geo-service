import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { expect, test } from 'vitest'
import { FRAME, renderApp } from '../../test/render'

const extent = {
    spatial: { xmin: 80, ymin: 26, xmax: 88, ymax: 30 },
    temporal: { start: '2024-01', end: '2024-03' },
}

const chirps = {
    dataset_id: 'chirps3_monthly',
    source_dataset_id: 'chirps3_monthly',
    dataset_name: 'Precipitation (CHIRPS3, monthly)',
    description: 'First line\nwraps here.\n\nSecond paragraph.',
    itemType: 'coverage',
    variable: 'precip',
    units: 'mm',
    period_type: 'monthly',
    source: 'CHIRPS v3',
    source_url: 'https://example.org/chirps',
    license: 'CC-BY-4.0',
    providers: [{ name: 'UCSB Climate Hazards Center', roles: [] }],
    extent,
    last_updated: '2026-09-01T07:58:03Z',
    links: [
        { href: '/datasets/chirps3_monthly', rel: 'self', title: 'Dataset detail' },
        { href: '/stac/rasters/chirps3_monthly/collection.json', rel: 'stac', title: 'STAC collection' },
        {
            href: 'https://browser.portolan-sdi.org/#/external/geo.example.org/stac/rasters/chirps3_monthly/collection.json',
            rel: 'alternate',
            title: 'Open in Portolan Browser',
        },
    ],
    publication: { status: 'published', published_at: '2026-09-01T07:58:03Z' },
    versions: [],
}

const chirpsTemplate = {
    id: 'chirps3_monthly',
    itemType: 'coverage',
    name: 'Precipitation (CHIRPS3, monthly)',
    ingestable: true,
    standard_name: 'precipitation_flux',
    sync: { kind: 'temporal' },
    display: { colormap: 'blues', range: [0, 'p98'] },
    ingestion: { plugin: 'pkg.Chirps' },
    ingest: { start: '2025-12', end: '2026-12', start_required: true, direction: 'past', format_hint: 'YYYY-MM' },
    license: { label: 'CHC terms of use', url: null, obligations: null },
}

const plan = {
    source_dataset_id: 'chirps3_monthly',
    sync_kind: 'temporal',
    action: 'append',
    reason: 'new periods',
    message: 'Two new periods, 2024-04 to 2024-05, are available.',
    target_end_source: 'source',
}

// As GET /datasets/{id}/latest-job answers for a sync that ended.
const synced = {
    job_id: 'job-1',
    href: '/ingestions/jobs/job-1',
    process: 'sync',
    status: 'successful',
    created_at: '2026-12-05T10:00:00Z',
    start: null,
    end: null,
    progress: { message: 'Completed' },
    error: null,
}

const accepted = () =>
    new Response(JSON.stringify({ status: 'accepted' }), {
        status: 202,
        headers: { Location: '/ingestions/jobs/job-2', 'Content-Type': 'application/json' },
    })

const noSchedules = { enabled: true, running: true, timezone: 'UTC', schedules: [] }

const weekly = {
    schedule_id: 'sync:chirps3_monthly',
    kind: 'sync',
    dataset_id: 'chirps3_monthly',
    cron: '0 6 * * mon',
    timezone: 'UTC',
    publish: true,
    max_attempts: 3,
    enabled: true,
    registered: true,
    next_check: '2026-12-07T06:00:00Z',
    links: { self: '/schedules/sync/chirps3_monthly', dataset: '/datasets/chirps3_monthly' },
    timing: { frequency: 'weekly', check_time: '06:00', weekday: 'mon', month_day: 5 },
}

const raster = {
    ...FRAME,
    'GET /datasets/chirps3_monthly': chirps,
    'GET /data-sources/chirps3_monthly': chirpsTemplate,
    'GET /sync/chirps3_monthly/plan': plan,
    'GET /stac/rasters/chirps3_monthly/collection.json': {
        assets: { thumbnail: { href: './thumbnail.png', roles: ['thumbnail'] } },
    },
}

const derivedTable = {
    ...chirps,
    dataset_id: 'precip_districts',
    dataset_name: 'Precipitation by district',
    itemType: 'table',
    links: [{ href: '/stac/tables/precip_districts/collection.json', rel: 'stac', title: 'STAC collection' }],
}

test('describes a raster dataset with what its template adds, and syncs it as a job', async () => {
    // The sync before was over when the page opened, so only the new one is news.
    let latest = synced
    const requests = renderApp('/datasets/chirps3_monthly', {
        ...raster,
        // Derived datasets are found by the `source_for` links in the dataset's own collection.
        'GET /datasets': { items: [chirps, derivedTable] },
        'GET /stac/rasters/chirps3_monthly/collection.json': {
            ...raster['GET /stac/rasters/chirps3_monthly/collection.json'],
            links: [{ rel: 'source_for', href: '../../tables/precip_districts/collection.json' }],
        },
        'GET /schedules': noSchedules,
        'GET /datasets/chirps3_monthly/latest-job': () => latest,
        'POST /sync/chirps3_monthly': () => {
            latest = { ...synced, job_id: 'job-2' }
            return accepted()
        },
    })
    // Longer than the default: the first test in the file also loads the page's code.
    const title = { name: 'Precipitation (CHIRPS3, monthly)' }
    expect(await screen.findByRole('heading', title, { timeout: 5000 })).toBeTruthy()
    expect(screen.getByRole('navigation', { name: 'Breadcrumb' }).textContent).toBe('Datasets / chirps3_monthly')
    // Published, so the thumbnail is the STAC collection's asset, resolved against the collection.
    expect((await screen.findByAltText(/Preview of/)).getAttribute('src')).toBe(
        `${window.location.origin}/stac/rasters/chirps3_monthly/thumbnail.png`,
    )
    expect(screen.getByText('Monthly')).toBeTruthy()
    expect(screen.getByText('2024-01 – 2024-03')).toBeTruthy()
    expect(screen.getByText('Second paragraph.')).toBeTruthy()
    expect(screen.getByText('precipitation_flux')).toBeTruthy()
    expect(screen.getByText('80.0000, 26.0000, 88.0000, 30.0000')).toBeTruthy()
    expect(screen.getByText('Fetched from its provider')).toBeTruthy()
    expect(screen.getByText('CHIRPS v3').closest('a')?.getAttribute('href')).toBe('https://example.org/chirps')
    expect(screen.getByText('UCSB Climate Hazards Center')).toBeTruthy()
    // The template's licence by its label, rather than the record's SPDX id.
    expect(screen.getByText('CHC terms of use')).toBeTruthy()
    expect(screen.getByText(/What this licence requires is not recorded here/)).toBeTruthy()
    // Access: the map viewer and a pipeline in the app, the record's links but itself.
    expect(screen.getByText('View as map').getAttribute('href')).toBe('/map?dataset=chirps3_monthly')
    // A raster has no rows to list.
    expect(screen.queryByText('View as table')).toBeNull()
    // Another map the dataset opens in comes next, under the map viewer.
    const portolan = screen.getByText('Open in Portolan Browser')
    expect(screen.getByText('View as map').nextElementSibling).toBe(portolan)
    expect(portolan.getAttribute('href')).toBe(
        'https://browser.portolan-sdi.org/#/external/geo.example.org/stac/rasters/chirps3_monthly/collection.json',
    )
    expect(screen.getByText('Create pipeline').closest('a')?.getAttribute('href')).toBe(
        '/new-pipeline?dataset=chirps3_monthly',
    )
    expect(screen.getByText('STAC collection').getAttribute('href')).toBe(
        '/stac/rasters/chirps3_monthly/collection.json',
    )
    expect(screen.queryByText('Dataset detail')).toBeNull()
    // Status and display: the range rule as the template states it, and the scale's name.
    expect(screen.getByText('New periods are added as the source publishes them')).toBeTruthy()
    expect(screen.getByText('p98').getAttribute('title')).toBe('98th percentile')
    expect(screen.getByText('blues')).toBeTruthy()
    expect((await screen.findByText('Precipitation by district')).getAttribute('href')).toBe(
        '/datasets/precip_districts',
    )
    expect(screen.getByText('Table')).toBeTruthy()

    expect(await screen.findByText(plan.message)).toBeTruthy()
    expect(screen.queryByText('Done.')).toBeNull()
    fireEvent.change(screen.getByLabelText('Sync through (optional)'), { target: { value: '2024-05' } })
    fireEvent.click(screen.getByRole('button', { name: 'Start sync' }))
    expect(await screen.findByText('Done.')).toBeTruthy()
    expect(requests.find((r) => r.call === 'POST /sync/chirps3_monthly')?.body).toEqual({
        end: '2024-05',
        publish: true,
    })
})

test('ingests a range again, as unpublished as it was, and shows why the last one failed', async () => {
    const requests = renderApp('/datasets/chirps3_monthly', {
        ...raster,
        'GET /extent': { bbox: [80, 26, 88, 30], name: 'Nepal' },
        'GET /datasets/chirps3_monthly': { ...chirps, publication: { status: 'unpublished' }, links: [] },
        'GET /datasets/chirps3_monthly/latest-job': { ...synced, status: 'failed', error: 'The provider is down' },
        'POST /ingestions': accepted,
    })
    expect(await screen.findByText('The provider is down')).toBeTruthy()
    fireEvent.click(await screen.findByText('Ingest a range again'))
    fireEvent.change(await screen.findByLabelText(/^Start/), { target: { value: '2024-01' } })
    // The label leads to this form's field, not to the sync form's beside it.
    expect((screen.getByLabelText(/^End/) as HTMLInputElement).value).toBe('2026-12')
    fireEvent.click(screen.getByText('Overwrite if already ingested'))
    fireEvent.click(screen.getByRole('button', { name: 'Ingest again' }))
    await waitFor(() =>
        expect(requests.find((r) => r.call === 'POST /ingestions')?.body).toEqual({
            dataset_id: 'chirps3_monthly',
            start: '2024-01',
            end: '2026-12',
            publish: false,
            overwrite: true,
        }),
    )
})

test('a derived dataset is rerun from its page', async () => {
    const requests = renderApp('/datasets/rain_anomaly', {
        ...FRAME,
        'GET /datasets/rain_anomaly': {
            ...chirps,
            dataset_id: 'rain_anomaly',
            source_dataset_id: 'rain_anomaly',
            dataset_name: 'Rain anomaly',
        },
        'GET /datasets': { items: [chirps] },
        'GET /data-sources/rain_anomaly': {
            id: 'rain_anomaly',
            itemType: 'coverage',
            ingestable: true,
            sync: { kind: 'static' },
            produced_by: { workflow: 'climate_anomaly' },
            recipe: {
                workflow: 'climate_anomaly',
                registered: true,
                input: 'chirps3_monthly',
                reads: ['chirps3_monthly'],
                parameters: [{ name: 'observed', description: '', value: 'chirps3_monthly', source: 'recipe' }],
                missing: { absent: [], drafts: [] },
            },
        },
        'POST /ingestions': accepted,
    })
    expect(await screen.findByText('climate_anomaly workflow')).toBeTruthy()
    expect(screen.queryByText('Ingest a range again')).toBeNull()
    // Its template says `static`, yet an update of its input computes it again.
    expect(screen.queryByText('Does not update')).toBeNull()
    fireEvent.click(await screen.findByRole('button', { name: 'Rerun' }))
    await waitFor(() =>
        expect(requests.find((r) => r.call === 'POST /ingestions')?.body).toEqual({
            dataset_id: 'rain_anomaly',
            publish: true,
            overwrite: false,
        }),
    )
})

test('creates a schedule from the suggestion for its period type, as the simple choices', async () => {
    const requests = renderApp('/datasets/chirps3_monthly', {
        ...raster,
        'GET /schedules': noSchedules,
        'POST /schedules/sync': new Response(JSON.stringify(weekly), { status: 201 }),
    })
    fireEvent.click(await screen.findByText('Schedule'))
    expect(await screen.findByText(/Not synced on a schedule/)).toBeTruthy()
    expect(await screen.findByText(/Suggested starting point for monthly data: weekly/)).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Check time (UTC)'), { target: { value: '07:30' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create schedule' }))
    await waitFor(() => expect(requests.some((r) => r.call === 'POST /schedules/sync')).toBe(true))
    expect(requests.find((r) => r.call === 'POST /schedules/sync')?.body).toEqual({
        dataset_id: 'chirps3_monthly',
        timing: { frequency: 'weekly', check_time: '07:30', weekday: 'mon', month_day: 5 },
        max_attempts: 3,
        enabled: true,
        publish: true,
    })
})

test('edits, pauses and deletes a stored schedule, opened from the Schedules page', async () => {
    // A cron expression no simple choice can say.
    const sixHourly = { ...weekly, cron: '0 */6 * * *', timing: null }
    const requests = renderApp('/datasets/chirps3_monthly#schedule', {
        ...raster,
        'GET /schedules': { ...noSchedules, schedules: [sixHourly] },
        'PUT /schedules/sync/chirps3_monthly': new Response(
            JSON.stringify({ detail: 'The schedule was saved, but the clock could not apply it' }),
            { status: 409 },
        ),
        'POST /schedules/sync/chirps3_monthly/pause': { ...sixHourly, enabled: false },
        'DELETE /schedules/sync/chirps3_monthly': new Response(null, { status: 204 }),
    })
    // The Schedules page's Edit opens the editor at the stored schedule, as its cron expression.
    expect(await screen.findByRole('button', { name: 'Save changes' })).toBeTruthy()
    expect(screen.getByText(/next 2026-12-07 06:00 UTC/)).toBeTruthy()
    const cron = screen.getByLabelText('Custom cron expression') as HTMLInputElement
    expect(cron.value).toBe('0 */6 * * *')
    fireEvent.change(cron, { target: { value: '15 */6 * * *' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(await screen.findByText('The schedule could not be saved')).toBeTruthy()
    expect(screen.getByText(/the clock could not apply it/)).toBeTruthy()
    expect(requests.find((r) => r.call === 'PUT /schedules/sync/chirps3_monthly')?.body).toEqual({
        cron: '15 */6 * * *',
        max_attempts: 3,
        enabled: true,
    })

    fireEvent.click(screen.getByRole('button', { name: 'Pause' }))
    await waitFor(() =>
        expect(requests.some((r) => r.call === 'POST /schedules/sync/chirps3_monthly/pause')).toBe(true),
    )

    fireEvent.click(screen.getByRole('button', { name: 'Delete schedule' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('Precipitation (CHIRPS3, monthly)')).toBeTruthy()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Delete schedule' }))
    await waitFor(() => expect(requests.some((r) => r.call === 'DELETE /schedules/sync/chirps3_monthly')).toBe(true))
    expect(screen.getByText('All schedules').closest('a')?.getAttribute('href')).toBe('/schedules')
})

test('refreshes a vector dataset, or says why it cannot be, and offers no colour scale', async () => {
    const api = {
        ...FRAME,
        'GET /datasets/districts': {
            ...chirps,
            dataset_id: 'districts',
            source_dataset_id: 'districts',
            dataset_name: 'Districts',
            itemType: 'feature',
            period_type: null,
            extent: { ...extent, temporal: { start: null, end: null } },
        },
        'GET /data-sources/districts': {
            id: 'districts',
            itemType: 'feature',
            name: 'Districts',
            provider: 'overture',
        },
        'GET /features/districts': {
            id: 'districts',
            refresh_blocked: "it was fetched by provider 'dhis2', but its data source now names 'overture'",
        },
        'POST /features/districts/refresh': accepted,
    }
    renderApp('/datasets/districts', api)
    expect(await screen.findByRole('heading', { name: 'Refresh' })).toBeTruthy()
    expect(
        await screen.findByText(
            "This collection cannot be refreshed here: it was fetched by provider 'dhis2', but its data source now names 'overture'.",
        ),
    ).toBeTruthy()
    expect(screen.getByRole('heading', { name: 'Status' })).toBeTruthy()
    expect(screen.queryByText('Colour scale')).toBeNull()
    // A collection is a pipeline's geometries, not its dataset, so no pipeline starts here.
    expect(screen.getByText('View as map')).toBeTruthy()
    expect(screen.getByText('View as table').getAttribute('href')).toBe('/table?dataset=districts')
    expect(screen.queryByText('Create pipeline')).toBeNull()

    cleanup()
    const requests = renderApp('/datasets/districts', { ...api, 'GET /features/districts': { id: 'districts' } })
    fireEvent.click(await screen.findByRole('button', { name: 'Refresh' }))
    // It stays published, as it is.
    await waitFor(() =>
        expect(requests.some((r) => r.call === 'POST /features/districts/refresh?publish=true')).toBe(true),
    )
})

test('a table computed by a pipeline: its size and the map from its STAC collection, its rows as CSV and JSON', async () => {
    const api = {
        ...FRAME,
        'GET /datasets/precip_districts': {
            ...chirps,
            dataset_id: 'precip_districts',
            source_dataset_id: 'precip_districts',
            dataset_name: 'Precipitation by district',
            itemType: 'table',
            license: 'other',
            license_url: null,
            links: [
                { href: '/stac/tables/precip_districts/collection.json', rel: 'stac', title: 'STAC collection' },
                { href: '/tables/precip_districts/rows?format=csv', rel: 'rows', title: 'Rows (CSV)' },
                { href: '/tables/precip_districts/rows', rel: 'rows', title: 'Rows (JSON)' },
            ],
            provenance: {
                producer_job_id: 'job-1',
                producer_job_href: '/jobs/job-1',
                process_sha256: 'f'.repeat(64),
                // The raster it was computed from and the feature collection it reports on.
                inputs: [
                    { dataset_id: 'chirps3_monthly', href: '/datasets/chirps3_monthly' },
                    { dataset_id: 'districts', href: '/datasets/districts' },
                ],
            },
        },
        'GET /datasets': {
            items: [chirps, { ...chirps, dataset_id: 'districts', dataset_name: 'Districts', itemType: 'feature' }],
        },
        'GET /data-sources/precip_districts': new Response(JSON.stringify({ detail: 'not found' }), { status: 404 }),
        // Drawn on the map because it has a render: it reports on features. How it was computed
        // comes from the published collection too, not the dataset API.
        'GET /stac/tables/precip_districts/collection.json': {
            type: 'Collection',
            'table:row_count': 1234,
            renders: { default: { assets: ['data'] } },
            assets: {},
            providers: [
                { name: 'UCSB Climate Hazards Center', roles: ['producer'] },
                {
                    name: 'Test GeoService',
                    roles: ['processor', 'host'],
                    'processing:lineage': 'Computed with openEO from chirps3_monthly, running aggregate_spatial.',
                    'processing:expression': {
                        format: 'openeo',
                        expression: { process_graph: { reduce: { process_id: 'aggregate_spatial', result: true } } },
                    },
                },
            ],
        },
    }
    renderApp('/datasets/precip_districts', api)
    expect(await screen.findByText('1,234')).toBeTruthy()
    expect(screen.queryByText(/Latest value/)).toBeNull()
    expect(screen.getByText('Rows (CSV)').getAttribute('href')).toBe('/tables/precip_districts/rows?format=csv')
    expect(screen.getByText('View as map').getAttribute('href')).toBe('/map?dataset=precip_districts')
    expect(screen.getByText('View as table').getAttribute('href')).toBe('/table?dataset=precip_districts')
    expect(screen.queryByText('Create pipeline')).toBeNull()
    // An operator sends the stored values on, through a pipeline on the table and the feature
    // collection its provenance names.
    await waitFor(() =>
        expect(screen.getByText('Send to DHIS2').closest('a')?.getAttribute('href')).toBe(
            '/new-pipeline?dataset=precip_districts&workflow=values_from_table&destination=dhis2&features=districts',
        ),
    )
    expect(screen.getByText('Send to DHIS2 takes a table with one value per feature and period.')).toBeTruthy()
    expect(screen.getByText(/The pipeline that computes this table writes its rows/)).toBeTruthy()
    expect(screen.getByText('Not specified')).toBeTruthy()
    expect(
        await screen.findByText('Computed with openEO from chirps3_monthly, running aggregate_spatial.'),
    ).toBeTruthy()
    expect(screen.getByText('openEO process graph')).toBeTruthy()
    expect(screen.getByText(/"process_id": "aggregate_spatial"/)).toBeTruthy()
    // The graph takes the digest's place.
    expect(screen.queryByText('f'.repeat(64))).toBeNull()
    // The job is not linked: only its owner may open it, and only until it is deleted.
    expect(screen.queryByText('Producing job')).toBeNull()

    // A viewer who is not an operator is not offered the pipeline.
    cleanup()
    renderApp('/datasets/precip_districts', {
        ...api,
        'GET /account': {
            authentication: true,
            signed_in: false,
            name: null,
            tier: 'public',
            actions_closed: 'sign-in',
        },
    })
    expect(await screen.findByText('1,234')).toBeTruthy()
    // The header's sign-in link: the account has been read.
    expect(await screen.findByText('Sign in')).toBeTruthy()
    expect(screen.queryByText('Send to DHIS2')).toBeNull()
    expect(screen.queryByText(/one value per feature and period/)).toBeNull()

    // A table saved once from a workflow run, with no period: nothing updates it, and DHIS2,
    // which takes a value per period, is not offered.
    cleanup()
    const saved = api['GET /datasets/precip_districts']
    renderApp('/datasets/precip_districts', {
        ...api,
        'GET /datasets/precip_districts': {
            ...saved,
            period_type: null,
            provenance: { ...saved.provenance, producer_kind: 'workflow_run', producer_job_id: null },
        },
    })
    expect(await screen.findByText(/Saved once from a workflow run/)).toBeTruthy()
    expect(
        screen.getByText(/a save without dates, or to a table with no period, replaces the whole table/),
    ).toBeTruthy()
    expect(screen.queryByText(/The pipeline that computes this table/)).toBeNull()
    expect(screen.queryByText('Send to DHIS2')).toBeNull()
})
