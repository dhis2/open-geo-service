import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react'
import { expect, test } from 'vitest'
import { FRAME, renderApp } from '../../test/render'

const EXTENT = { 'GET /extent': { bbox: [80, 26, 88, 30], name: 'Nepal' } }
const NOTHING_INGESTED = { 'GET /datasets': { items: [] } }

// Shaped as GET /data-sources/{id} answers for a raster template: the template, coverage, license and ingest.
const chirps = {
    id: 'chirps3_precipitation_daily',
    name: 'Precipitation (CHIRPS3, daily)',
    short_name: 'Precipitation',
    description: 'Daily rainfall.\n\nFrom stations and satellites.',
    variable: 'precip',
    units: 'mm',
    period_type: 'daily',
    source: 'CHIRPS v3',
    source_url: 'https://www.chc.ucsb.edu/data/chirps3',
    extents: { spatial: { bbox: [-180, -50, 180, 50] }, temporal: { begin: '1981-01-01' } },
    sync: { kind: 'temporal' },
    ingestion: { plugin: 'open_geo_service.plugins.rasters.chirps3.Chirps3DailyPlugin' },
    display: { colormap: ['#ffffff', '#0000ff'], range: [0, 'p98'], midpoint: 0 },
    itemType: 'coverage',
    ingestable: true,
    has_data: false,
    coverage: { temporal: { start: null, end: null } },
    license: { label: 'CC-BY-4.0', url: null, obligations: ['attribution'] },
    ingest: {
        start: '2025-12-05',
        end: '2026-12-05',
        start_required: true,
        direction: 'past',
        format_hint: 'YYYY-MM-DD',
    },
}

const job = (status: string) => ({
    jobID: 'job-1',
    status,
    type: 'process',
    processID: 'ingestion',
    attempt: 1,
    maxAttempts: 1,
    cancelRequested: false,
    createdAt: '2026-12-05T10:00:00Z',
    executorKind: 'thread',
    progress: { message: status === 'successful' ? 'Ingested 365 periods' : 'Fetching' },
})

const accepted = () =>
    new Response(JSON.stringify({ ingestion_id: 'job-1', status: 'accepted', dataset: null }), {
        status: 202,
        headers: { 'Content-Type': 'application/json', Location: '/ingestions/jobs/job-1' },
    })

test('describes a raster data source and ingests it as a job, then links to the dataset', async () => {
    const requests = renderApp('/data-sources/chirps3_precipitation_daily', {
        ...FRAME,
        ...EXTENT,
        ...NOTHING_INGESTED,
        'GET /data-sources/chirps3_precipitation_daily': chirps,
        'POST /ingestions': accepted,
        'GET /ingestions/jobs/job-1': job('successful'),
    })
    await screen.findByRole('heading', { name: 'Precipitation (CHIRPS3, daily)' })
    expect(screen.getByText('From stations and satellites.')).toBeTruthy()
    expect(screen.getByText('CHIRPS v3').closest('a')?.getAttribute('href')).toBe(chirps.source_url)
    expect(screen.getByText('1981-01-01 – …')).toBeTruthy()
    expect(screen.getByText('New periods are added as the source publishes them')).toBeTruthy()
    expect(screen.getByText('p98').getAttribute('title')).toBe('98th percentile')
    expect(screen.getByText(/centred on 0/)).toBeTruthy()
    expect(screen.getByText('Custom')).toBeTruthy()
    expect(screen.getByText('Serving or sharing this data requires attribution.')).toBeTruthy()

    const start = (await screen.findByLabelText(/^Start/)) as HTMLInputElement
    expect(start.value).toBe('2025-12-05')
    fireEvent.change(start, { target: { value: '2026-01-01' } })
    fireEvent.click(screen.getByText('Overwrite if already ingested'))
    fireEvent.click(screen.getByRole('button', { name: 'Ingest' }))

    expect(await screen.findByText('Ingested 365 periods')).toBeTruthy()
    expect(requests.find((r) => r.call === 'POST /ingestions')?.body).toEqual({
        dataset_id: 'chirps3_precipitation_daily',
        start: '2026-01-01',
        end: '2026-12-05',
        publish: true,
        overwrite: true,
    })
    expect(screen.getByText('View the dataset').closest('a')?.getAttribute('href')).toBe(
        '/datasets/chirps3_precipitation_daily',
    )
})

test('asks for a start where the data source requires one, before sending anything', async () => {
    const requests = renderApp('/data-sources/chirps3_precipitation_daily', {
        ...FRAME,
        ...EXTENT,
        ...NOTHING_INGESTED,
        'GET /data-sources/chirps3_precipitation_daily': {
            ...chirps,
            license: { label: 'ODC-By-1.0', url: null, obligations: null },
        },
    })
    const start = (await screen.findByLabelText(/^Start/)) as HTMLInputElement
    // A licence whose terms are not recorded says so, rather than reading as one with none.
    expect(screen.getByText(/What this licence requires is not recorded here/)).toBeTruthy()
    fireEvent.change(start, { target: { value: '' } })
    fireEvent.click(screen.getByRole('button', { name: 'Ingest' }))
    expect(await screen.findByText('A start period is required')).toBeTruthy()
    expect(requests.some((r) => r.call.startsWith('POST'))).toBe(false)
})

test('shows why the server refuses an ingestion, and why its job failed', async () => {
    const routes: Record<string, unknown> = {
        ...FRAME,
        ...EXTENT,
        ...NOTHING_INGESTED,
        'GET /data-sources/chirps3_precipitation_daily': chirps,
        'POST /ingestions': new Response(JSON.stringify({ detail: 'No extent configured' }), { status: 404 }),
    }
    renderApp('/data-sources/chirps3_precipitation_daily', routes)
    fireEvent.click(await screen.findByRole('button', { name: 'Ingest' }))
    expect(await screen.findByText('No extent configured')).toBeTruthy()

    // A provider's refusal arrives in the job, with the message the server's 502 carries.
    const refusal = 'The data provider arco.datastores.ecmwf.int answered 401 Unauthorized'
    routes['POST /ingestions'] = accepted
    routes['GET /ingestions/jobs/job-1'] = { ...job('failed'), error: { type: 'HTTPStatusError', message: refusal } }
    fireEvent.click(screen.getByRole('button', { name: 'Ingest' }))
    expect(await screen.findByText(refusal)).toBeTruthy()
    expect(screen.getByText('Failed')).toBeTruthy()
})

test('asks a viewer who is not an operator to sign in as one, in place of the form', async () => {
    renderApp('/data-sources/chirps3_precipitation_daily', {
        ...FRAME,
        ...EXTENT,
        ...NOTHING_INGESTED,
        'GET /account': {
            authentication: true,
            signed_in: true,
            name: 'Ada',
            tier: 'reader',
            actions_closed: 'sign-in',
        },
        'GET /data-sources/chirps3_precipitation_daily': chirps,
    })
    expect(await screen.findByText(/You are signed in as Ada, who is not an operator/)).toBeTruthy()
    // Back to the page it was opened from, as the browser's address names it.
    expect(screen.getByRole('link', { name: 'Sign in' }).getAttribute('href')).toMatch(/^\/sign-in\?next=/)
    expect(screen.queryByRole('button', { name: 'Ingest' })).toBeNull()
})

test('a table data source takes no overwrite and an optional start, and says it is ingested', async () => {
    const routes: Record<string, unknown> = {
        ...FRAME,
        ...EXTENT,
        'GET /datasets': {
            items: [
                {
                    dataset_id: 'district_rainfall',
                    source_dataset_id: 'district_rainfall',
                    dataset_name: 'Rainfall by district',
                    itemType: 'table',
                    extent: { temporal: { start: '2026-01', end: '2026-02' } },
                    publication: { status: 'published' },
                },
            ],
        },
        'GET /data-sources/district_rainfall': {
            id: 'district_rainfall',
            name: 'Rainfall by district',
            period_type: 'monthly',
            schema: 'aggregation',
            collection: 'districts',
            itemType: 'table',
            ingestable: true,
            has_data: true,
            license: { label: null, url: null, obligations: [] },
            ingest: { start: '', end: '', start_required: false, direction: 'table', format_hint: 'YYYY-MM' },
        },
        'POST /ingestions': accepted,
        'GET /ingestions/jobs/job-1': job('running'),
    }
    const requests = renderApp('/data-sources/district_rainfall', routes)
    expect(await screen.findByText(/Already ingested for 2026-01 – 2026-02/)).toBeTruthy()
    expect(
        screen.getByText('Ingesting again replaces the rows of the periods it fetches and keeps the rest.'),
    ).toBeTruthy()
    expect(screen.getByText('districts')).toBeTruthy()
    expect(screen.getByText('Start (optional)')).toBeTruthy()
    expect(screen.queryByText('Overwrite if already ingested')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Ingest' }))
    expect(await screen.findByText('Fetching')).toBeTruthy()
    expect(requests.find((r) => r.call === 'POST /ingestions')?.body).toEqual({
        dataset_id: 'district_rainfall',
        start: null,
        end: null,
        publish: true,
        overwrite: false,
    })
    // While the job runs the form cannot start another.
    const button = screen.getByRole('button', { name: 'Ingest' }) as HTMLButtonElement
    expect(button.disabled).toBe(true)
    // A job that can no longer be read is not waited for.
    routes['GET /ingestions/jobs/job-1'] = () => new Response(JSON.stringify({ detail: 'gone' }), { status: 404 })
    expect(await screen.findByText('The job could not be followed', {}, { timeout: 3000 })).toBeTruthy()
    expect(button.disabled).toBe(false)
    const polls = requests.filter((r) => r.call === 'GET /ingestions/jobs/job-1').length
    await new Promise((resolve) => setTimeout(resolve, 1500))
    expect(requests.filter((r) => r.call === 'GET /ingestions/jobs/job-1').length).toBe(polls)
})

test('a feature data source is fetched through its refresh route, and shows what its licence requires', async () => {
    const requests = renderApp('/data-sources/overture_divisions', {
        ...FRAME,
        ...NOTHING_INGESTED,
        'GET /data-sources/overture_divisions': {
            id: 'overture_divisions',
            name: 'Administrative divisions (Overture Maps)',
            provider: 'overture',
            attribution: '© OpenStreetMap contributors',
            id_property: 'id',
            params: { theme: 'divisions', filters: { subtype: 'county' } },
            itemType: 'feature',
            ingestable: true,
            has_data: false,
            license: { label: 'ODbL-1.0', url: null, obligations: ['attribution', 'share-alike'] },
        },
        'POST /features/overture_divisions/refresh': () =>
            new Response(JSON.stringify({ job_id: 'job-1', status: 'accepted', href: '/ingestions/jobs/job-1' }), {
                status: 202,
                headers: { 'Content-Type': 'application/json', Location: '/ingestions/jobs/job-1' },
            }),
        'GET /ingestions/jobs/job-1': job('successful'),
    })
    await screen.findByRole('heading', { name: 'Administrative divisions (Overture Maps)' })
    expect(screen.getByText('vector')).toBeTruthy()
    expect(screen.getByText('subtype: county')).toBeTruthy()
    expect(screen.getByText('Serving or sharing this collection requires attribution and share-alike.')).toBeTruthy()
    expect(screen.queryByText('Updates and display')).toBeNull()

    fireEvent.click(screen.getByText('Publish after fetching'))
    fireEvent.click(screen.getByRole('button', { name: 'Fetch' }))
    expect(await screen.findByText('View the collection')).toBeTruthy()
    expect(requests.some((r) => r.call === 'POST /features/overture_divisions/refresh?publish=false')).toBe(true)
})

// Shaped as GET /data-sources/{id} answers for a derived template: `recipe` in place of `ingest`.
const anomaly = {
    ...chirps,
    id: 'rain_anomaly',
    name: 'Precipitation anomaly',
    ingestable: true,
    ingest: undefined,
    ingestion: undefined,
    produced_by: { workflow: 'climate_anomaly', arguments: {} },
    status: 'waiting_for_input',
    recipe: {
        workflow: 'climate_anomaly',
        registered: true,
        input: 'rain',
        reads: ['rain', 'rain_normal'],
        parameters: [
            { name: 'observed_dataset_id', description: 'Observed', value: 'rain', source: 'recipe' },
            { name: 'normal_dataset_id', description: 'Normal', value: 'rain_normal', source: 'recipe' },
            { name: 'temporal_extent', description: 'Range', value: null, source: 'input' },
            { name: 'method', description: 'Method', value: 'absolute', source: 'default' },
        ],
        missing: { absent: ['rain_normal'], drafts: ['rain'] },
    },
}

const held = (id: string, status: string) => ({
    dataset_id: id,
    source_dataset_id: id,
    dataset_name: id,
    itemType: 'coverage',
    extent: { temporal: { start: '1991-01', end: '2026-01' } },
    publication: { status },
})

const openeoJob = (status: string) => ({ id: 'run-1', status, created: '2026-12-09T10:00:00Z', process: {} })

test('a derived data source without a recipe, or saved by an openEO job, offers nothing to run', async () => {
    renderApp('/data-sources/rain_normal', {
        ...FRAME,
        ...NOTHING_INGESTED,
        'GET /data-sources/rain_normal': {
            ...anomaly,
            id: 'rain_normal',
            ingestable: false,
            produced_by: 'climate_normal',
            status: 'missing_recipe',
            recipe: { workflow: 'climate_normal', registered: true },
        },
    })
    expect(await screen.findByText('No recipe')).toBeTruthy()
    expect(screen.getByText('openEO editor', { selector: 'main a' }).getAttribute('href')).toBe('/openeo/')
    // The same pill as on the list.
    expect(screen.getByText('Missing recipe')).toBeTruthy()
    expect(screen.getByText('climate_normal').closest('a')?.getAttribute('href')).toBe('/workflows/climate_normal')
    expect(screen.queryByRole('button')).toBeNull()

    cleanup()
    renderApp('/data-sources/rain_hotspots', {
        ...FRAME,
        'GET /datasets': { items: [held('rain_hotspots', 'published')] },
        'GET /data-sources/rain_hotspots': {
            ...anomaly,
            id: 'rain_hotspots',
            produced_by: undefined,
            status: undefined,
            ingestable: false,
            recipe: { workflow: null, registered: false },
        },
    })
    expect(await screen.findByText('Saved by an openEO job')).toBeTruthy()
    expect(await screen.findByText('Created')).toBeTruthy()
    expect(screen.queryByRole('button')).toBeNull()
})

const ready = { ...anomaly, status: 'ready', recipe: { ...anomaly.recipe, missing: { absent: [], drafts: [] } } }
const published = [held('rain', 'published'), held('rain_normal', 'published')]
const queued = () =>
    new Response(JSON.stringify({ ingestion_id: 'run-1', status: 'queued', dataset: null }), {
        status: 202,
        headers: { 'Content-Type': 'application/json', Location: '/geoservice/jobs/run-1' },
    })

test('a derived data source shows its recipe, and what to publish before it can be created', async () => {
    renderApp('/data-sources/rain_anomaly', {
        ...FRAME,
        'GET /datasets': { items: [held('rain', 'unpublished')] },
        'GET /data-sources/rain_anomaly': anomaly,
        'GET /data-sources': [
            { id: 'rain', name: 'Rain', itemType: 'coverage', ingestable: true },
            { id: 'rain_normal', name: 'Rain normal', itemType: 'coverage', ingestable: true },
        ],
    })
    await screen.findByRole('heading', { name: 'Precipitation anomaly' })
    // Waiting for its inputs, the normal state, has no pill; its inputs say what to do.
    expect(screen.queryByText('Ready')).toBeNull()
    // Each input by name, under the parameter that names it, linked to its data source page, where
    // it is created or published, and tagged with what POST /ingestions would refuse it for.
    const rain = await screen.findByText('Rain', { selector: 'dd a' })
    expect(rain.getAttribute('href')).toBe('/data-sources/rain')
    expect(rain.closest('dd')?.textContent).toBe('Rainunpublished')
    expect(screen.getByText('Rain normal').closest('dd')?.textContent).toBe('Rain normalnot created')
    expect(screen.getByText('Rain normal').closest('dd')?.previousElementSibling?.textContent).toBe('normal_dataset_id')
    // The settings apart from them; the range is the input's, as far as it is published.
    expect(screen.getByText('All of Rain')).toBeTruthy()
    expect(screen.getByText(/absolute/).textContent).toBe('absolute (default)')
    expect(screen.getByText(/Recomputed each time Rain updates/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Create dataset' }).hasAttribute('disabled')).toBe(true)
})

test('a derived data source whose workflow can no longer run it says why, with the button disabled', async () => {
    const problem = "workflow 'climate_anomaly' does not publish a dataset named by output_dataset_id"
    renderApp('/data-sources/rain_anomaly', {
        ...FRAME,
        'GET /datasets': { items: published },
        'GET /data-sources/rain_anomaly': { ...ready, recipe: { ...ready.recipe, reads: [], problem } },
    })
    expect(await screen.findByText('Workflow cannot run')).toBeTruthy()
    expect(screen.getByText(new RegExp(problem))).toBeTruthy()
    expect(screen.getByText(/Its workflow must be fixed first/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Create dataset' }).hasAttribute('disabled')).toBe(true)
})

test('a derived data source is created as an openEO job, followed until it is published', async () => {
    const requests = renderApp('/data-sources/rain_anomaly', {
        ...FRAME,
        'GET /datasets': { items: published },
        'GET /data-sources/rain_anomaly': ready,
        'POST /ingestions': queued,
        'GET /jobs/run-1': openeoJob('finished'),
    })
    expect(await screen.findByText('All of rain, 1991-01 – 2026-01')).toBeTruthy()
    fireEvent.click(await screen.findByRole('button', { name: 'Create dataset' }))
    expect(await screen.findByText('The dataset was computed and published.')).toBeTruthy()
    // The whole range: a start, an end, overwrite or publish: false would be refused.
    expect(requests.find((r) => r.call === 'POST /ingestions')?.body).toEqual({
        dataset_id: 'rain_anomaly',
        publish: true,
        overwrite: false,
    })
    expect(screen.getByText('View the dataset').closest('a')?.getAttribute('href')).toBe('/datasets/rain_anomaly')
})

test('a created derived dataset is rerun from its page, and a failed run says why', async () => {
    renderApp('/data-sources/rain_anomaly', {
        ...FRAME,
        'GET /datasets': { items: [...published, held('rain_anomaly', 'published')] },
        'GET /data-sources/rain_anomaly': ready,
        'POST /ingestions': queued,
        'GET /jobs/run-1': openeoJob('error'),
        // The job record leaves the error to its logs.
        'GET /jobs/run-1/logs?level=error': {
            level: 'error',
            logs: [{ id: '1', level: 'error', message: 'rain has no 2026-02' }],
        },
    })
    fireEvent.click(await screen.findByRole('button', { name: 'Rerun' }))
    expect(await screen.findByText('rain has no 2026-02')).toBeTruthy()
    expect(screen.getByText('Failed')).toBeTruthy()
})

test('says an unknown data source could not be loaded', async () => {
    renderApp('/data-sources/nope', {
        ...FRAME,
        ...NOTHING_INGESTED,
        'GET /data-sources/nope': new Response(JSON.stringify({ detail: "Data source 'nope' not found" }), {
            status: 404,
        }),
    })
    expect(await screen.findByText("Data source 'nope' not found")).toBeTruthy()
    await waitFor(() => expect(screen.getByText('The data source could not be loaded')).toBeTruthy())
})
