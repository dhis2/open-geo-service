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
    providers: [
        { name: 'UCSB Climate Hazards Center', url: 'https://www.chc.ucsb.edu' },
        { name: 'dynamical.org', url: 'https://dynamical.org' },
    ],
    attribution: 'Funk et al. (2026)',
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

// As GET /datasets/{id}/latest-job answers for an ingestion.
const job = (status: string, more = {}) => ({
    job_id: 'job-1',
    href: '/ingestions/jobs/job-1',
    process: 'ingestion',
    status,
    created_at: '2026-12-05T10:00:00Z',
    start: '2026-01-01',
    end: null,
    progress: { message: 'Wrote 2026-05-26', percent: 40, done: 146, total: 365 },
    error: null,
    ...more,
})

const accepted = () =>
    new Response(JSON.stringify({ ingestion_id: 'job-1', status: 'accepted', dataset: null }), {
        status: 202,
        headers: { 'Content-Type': 'application/json', Location: '/ingestions/jobs/job-1' },
    })

test('describes a dataset not added yet, adds it, and turns into its page when the job ends', async () => {
    const id = 'chirps3_precipitation_daily'
    const routes: Record<string, unknown> = {
        ...FRAME,
        ...EXTENT,
        ...NOTHING_INGESTED,
        [`GET /data-sources/${id}`]: chirps,
        [`GET /datasets/${id}/latest-job`]: () => null,
        'POST /ingestions': () => {
            routes[`GET /datasets/${id}/latest-job`] = job('running')
            return accepted()
        },
    }
    // A data source's old address leads to the dataset's.
    const requests = renderApp(`/data-sources/${id}`, routes)
    // The first render also loads the page's module.
    await screen.findByRole('heading', { name: 'Precipitation (CHIRPS3, daily)' }, { timeout: 5000 })
    expect(screen.getByText('From stations and satellites.')).toBeTruthy()
    expect(screen.getByText('CHIRPS v3').closest('a')?.getAttribute('href')).toBe(chirps.source_url)
    // Each provider links to its own page.
    const centre = screen.getByText('UCSB Climate Hazards Center')
    expect(centre.getAttribute('href')).toBe('https://www.chc.ucsb.edu')
    expect(centre.closest('dd')?.textContent).toBe('UCSB Climate Hazards Center, dynamical.org')
    expect(screen.getByText('not added')).toBeTruthy()
    expect(screen.getByText(/available 1981-01-01 – …/)).toBeTruthy()
    expect(screen.getByText(chirps.ingestion.plugin)).toBeTruthy()
    expect(screen.getByText('New periods are added as the source publishes them')).toBeTruthy()
    expect(screen.getByText('p98').getAttribute('title')).toBe('98th percentile')
    expect(screen.getByText(/centred on 0/)).toBeTruthy()
    expect(screen.getByText('Custom')).toBeTruthy()
    expect(screen.getByText('Serving or sharing this data requires attribution.')).toBeTruthy()
    expect(screen.getByText('Credit: Funk et al. (2026)')).toBeTruthy()

    const start = (await screen.findByLabelText(/^Start/)) as HTMLInputElement
    expect(start.value).toBe('2025-12-05')
    fireEvent.change(start, { target: { value: '2026-01-01' } })
    // Nothing is held yet, so there is nothing to overwrite.
    expect(screen.queryByText('Overwrite if already ingested')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Add dataset' }))

    expect(await screen.findByText('Ingesting 2026-01-01 to latest')).toBeTruthy()
    expect(screen.getByRole('progressbar').getAttribute('aria-valuenow')).toBe('40')
    expect(screen.getByText('Wrote 2026-05-26 · 146 of 365')).toBeTruthy()
    expect(requests.find((r) => r.call === 'POST /ingestions')?.body).toEqual({
        dataset_id: id,
        start: '2026-01-01',
        end: '2026-12-05',
        publish: true,
        overwrite: false,
    })
    // Its progress takes the form's place, for whoever opens the page.
    expect(screen.getByText('adding')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Add dataset' })).toBeNull()

    routes[`GET /datasets/${id}`] = {
        ...held(id, 'published'),
        extent: { spatial: { xmin: 80, ymin: 26, xmax: 88, ymax: 30 }, temporal: { start: '2026-01', end: '2026-12' } },
    }
    routes[`GET /datasets/${id}/latest-job`] = job('successful')
    // The dataset's page, without a reload, which still says how the job ended.
    expect(await screen.findByRole('heading', { name: 'Access' }, { timeout: 3000 })).toBeTruthy()
    // Where the progress was, rather than under Updates as for a later job.
    const done = screen.getByText('Done')
    expect(done.closest('section')).toBeNull()
    const preview = screen.getByText('Preview shown once published')
    expect(done.compareDocumentPosition(preview)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    expect(screen.queryByRole('button', { name: 'Add dataset' })).toBeNull()
})

test('asks for a start where the provider needs one, before sending anything', async () => {
    const requests = renderApp('/datasets/chirps3_precipitation_daily', {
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
    fireEvent.click(screen.getByRole('button', { name: 'Add dataset' }))
    expect(await screen.findByText('A start period is required')).toBeTruthy()
    expect(requests.some((r) => r.call.startsWith('POST'))).toBe(false)
})

test('shows why the server refuses an ingestion, and to every visitor why the last one failed', async () => {
    const id = 'chirps3_precipitation_daily'
    const routes: Record<string, unknown> = {
        ...FRAME,
        ...EXTENT,
        ...NOTHING_INGESTED,
        [`GET /data-sources/${id}`]: chirps,
        'POST /ingestions': new Response(JSON.stringify({ detail: 'No extent configured' }), { status: 404 }),
    }
    renderApp(`/datasets/${id}`, routes)
    fireEvent.click(await screen.findByRole('button', { name: 'Add dataset' }))
    expect(await screen.findByText('No extent configured')).toBeTruthy()

    // A provider's refusal arrives in the job, which the page finds by the dataset's id.
    cleanup()
    const refusal = 'The data provider arco.datastores.ecmwf.int answered 401 Unauthorized'
    routes[`GET /datasets/${id}/latest-job`] = job('failed', { error: refusal })
    renderApp(`/datasets/${id}`, routes)
    expect(await screen.findByText(refusal)).toBeTruthy()
    expect(screen.getByText('The last ingestion failed (started 2026-12-05 10:00 UTC)')).toBeTruthy()
    expect(screen.getByText('failed')).toBeTruthy()
    // It can be tried again.
    expect(((await screen.findByRole('button', { name: 'Add dataset' })) as HTMLButtonElement).disabled).toBe(false)

    // One that succeeded before the page opened is not news, as after its dataset was deleted.
    cleanup()
    routes[`GET /datasets/${id}/latest-job`] = job('successful')
    renderApp(`/datasets/${id}`, routes)
    expect(await screen.findByRole('button', { name: 'Add dataset' })).toBeTruthy()
    expect(screen.queryByText('Done')).toBeNull()
    expect(screen.getByText('not added')).toBeTruthy()

    // Nor is one that was cancelled a failure.
    cleanup()
    routes[`GET /datasets/${id}/latest-job`] = job('cancelled')
    renderApp(`/datasets/${id}`, routes)
    expect(await screen.findByText('not added')).toBeTruthy()
    expect(screen.queryByText('Cancelled')).toBeNull()

    // Cancelled while the page is open, it uncovers the job before it, which is not news either.
    cleanup()
    routes[`GET /datasets/${id}/latest-job`] = job('running', { job_id: 'job-2', created_at: '2026-12-06T10:00:00Z' })
    renderApp(`/datasets/${id}`, routes)
    expect(await screen.findByText('adding')).toBeTruthy()
    routes[`GET /datasets/${id}/latest-job`] = job('successful')
    expect(await screen.findByText('not added', {}, { timeout: 3000 })).toBeTruthy()
})

test('asks a viewer who is not an operator to sign in as one, in place of the form', async () => {
    renderApp('/datasets/chirps3_precipitation_daily', {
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
    expect(screen.queryByRole('button', { name: 'Add dataset' })).toBeNull()
})

test('a table takes an optional start, and reports on its feature collection', async () => {
    const requests = renderApp('/datasets/district_rainfall', {
        ...FRAME,
        ...EXTENT,
        ...NOTHING_INGESTED,
        'GET /data-sources/district_rainfall': {
            id: 'district_rainfall',
            name: 'Rainfall by district',
            period_type: 'monthly',
            schema: 'aggregation',
            collection: 'districts',
            itemType: 'table',
            ingestable: true,
            has_data: false,
            license: { label: null, url: null, obligations: [] },
            ingest: { start: '', end: '', start_required: false, direction: 'table', format_hint: 'YYYY-MM' },
        },
        'POST /ingestions': accepted,
    })
    expect(await screen.findByText('Start (optional)')).toBeTruthy()
    expect(screen.getByText('districts')).toBeTruthy()
    fireEvent.click(screen.getByText('Publish after ingestion'))
    fireEvent.click(screen.getByRole('button', { name: 'Add dataset' }))
    await waitFor(() =>
        expect(requests.find((r) => r.call === 'POST /ingestions')?.body).toEqual({
            dataset_id: 'district_rainfall',
            start: null,
            end: null,
            publish: false,
            overwrite: false,
        }),
    )
})

test('a feature collection is added through its refresh route, and shows what its licence requires', async () => {
    const requests = renderApp('/datasets/overture_divisions', {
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
    })
    await screen.findByRole('heading', { name: 'Administrative divisions (Overture Maps)' })
    expect(screen.getByText('vector')).toBeTruthy()
    expect(screen.getByText('subtype: county')).toBeTruthy()
    expect(screen.getByText('Serving or sharing this collection requires attribution and share-alike.')).toBeTruthy()
    expect(screen.queryByText('Display')).toBeNull()
    expect(screen.getByText('Credit: © OpenStreetMap contributors')).toBeTruthy()

    fireEvent.click(screen.getByText('Publish after fetching'))
    fireEvent.click(screen.getByRole('button', { name: 'Add dataset' }))
    await waitFor(() =>
        expect(requests.some((r) => r.call === 'POST /features/overture_divisions/refresh?publish=false')).toBe(true),
    )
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

// As GET /datasets/{id}/latest-job answers for a recipe's run, an openEO job, which reports no progress.
const run = (status: string, error: string | null = null) =>
    job(status, { job_id: 'run-1', href: '/jobs/run-1', process: 'derivation', start: null, progress: {}, error })

test('a derived dataset without a recipe, or that an openEO job saves, offers nothing to run', async () => {
    renderApp('/datasets/rain_normal', {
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
    expect(screen.getByText('missing recipe')).toBeTruthy()
    for (const link of screen.getAllByText('climate_normal', { selector: 'a' })) {
        expect(link.getAttribute('href')).toBe('/workflows/climate_normal')
    }
    expect(screen.queryByRole('button')).toBeNull()

    // The template a job wrote before it failed to save the dataset.
    cleanup()
    renderApp('/datasets/rain_hotspots', {
        ...FRAME,
        ...NOTHING_INGESTED,
        'GET /data-sources/rain_hotspots': {
            ...anomaly,
            id: 'rain_hotspots',
            generated: true,
            produced_by: undefined,
            status: undefined,
            ingestable: false,
            recipe: { workflow: null, registered: false },
        },
    })
    expect(await screen.findByText('This dataset has not been created yet.')).toBeTruthy()
    expect(screen.queryByRole('button')).toBeNull()
})

const ready = { ...anomaly, status: 'ready', recipe: { ...anomaly.recipe, missing: { absent: [], drafts: [] } } }
const published = [held('rain', 'published'), held('rain_normal', 'published')]
const queued = () =>
    new Response(JSON.stringify({ ingestion_id: 'run-1', status: 'queued', dataset: null }), {
        status: 202,
        headers: { 'Content-Type': 'application/json', Location: '/geoservice/jobs/run-1' },
    })

test('a derived dataset shows its recipe, and what to publish before it can be created', async () => {
    renderApp('/datasets/rain_anomaly', {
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
    // Each input by name, under the parameter that names it, linked to its page, where it is added,
    // and tagged with what POST /ingestions would refuse it for.
    const rain = await screen.findByText('Rain', { selector: 'dd a' })
    expect(rain.getAttribute('href')).toBe('/datasets/rain')
    expect(rain.closest('dd')?.textContent).toBe('Rainunpublished')
    expect(screen.getByText('Rain normal').closest('dd')?.textContent).toBe('Rain normalnot added')
    expect(screen.getByText('Rain normal').closest('dd')?.previousElementSibling?.textContent).toBe('normal_dataset_id')
    // The settings apart from them; the range is the input's, as far as it is published.
    expect(screen.getByText('All of Rain')).toBeTruthy()
    expect(screen.getByText(/absolute/).textContent).toBe('absolute (default)')
    expect(screen.getByText(/Recomputed each time Rain updates/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Create dataset' }).hasAttribute('disabled')).toBe(true)
})

test('a derived dataset whose workflow can no longer run it says why, with the button disabled', async () => {
    const problem = "workflow 'climate_anomaly' does not publish a dataset named by output_dataset_id"
    renderApp('/datasets/rain_anomaly', {
        ...FRAME,
        'GET /datasets': { items: published },
        'GET /data-sources/rain_anomaly': { ...ready, recipe: { ...ready.recipe, reads: [], problem } },
    })
    expect(await screen.findByText('Workflow cannot run')).toBeTruthy()
    expect(screen.getByText(new RegExp(problem))).toBeTruthy()
    expect(screen.getByText(/Its workflow must be fixed first/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Create dataset' }).hasAttribute('disabled')).toBe(true)
})

test('a derived dataset is created as an openEO job, whose failure says why to whoever may know', async () => {
    const routes: Record<string, unknown> = {
        ...FRAME,
        'GET /datasets': { items: published },
        'GET /data-sources/rain_anomaly': ready,
        'GET /datasets/rain_anomaly/latest-job': () => null,
        'POST /ingestions': () => {
            routes['GET /datasets/rain_anomaly/latest-job'] = run('running')
            return queued()
        },
    }
    const requests = renderApp('/datasets/rain_anomaly', routes)
    expect(await screen.findByText('All of rain, 1991-01 – 2026-01')).toBeTruthy()
    fireEvent.click(await screen.findByRole('button', { name: 'Create dataset' }))
    expect(await screen.findByText('Computing the dataset…')).toBeTruthy()
    // The whole range: a start, an end, overwrite or publish: false would be refused.
    expect(requests.find((r) => r.call === 'POST /ingestions')?.body).toEqual({
        dataset_id: 'rain_anomaly',
        publish: true,
        overwrite: false,
    })
    routes['GET /datasets/rain_anomaly/latest-job'] = run('failed', 'rain has no 2026-02')
    expect(await screen.findByText('rain has no 2026-02', {}, { timeout: 3000 })).toBeTruthy()

    // The API tells only an operator why.
    cleanup()
    routes['GET /datasets/rain_anomaly/latest-job'] = run('failed')
    renderApp('/datasets/rain_anomaly', routes)
    expect(await screen.findByText('Contact an administrator for details.')).toBeTruthy()
})

test('says an id that names neither a dataset nor a data source could not be loaded', async () => {
    renderApp('/datasets/nope', {
        ...FRAME,
        'GET /data-sources/nope': new Response(JSON.stringify({ detail: "Data source 'nope' not found" }), {
            status: 404,
        }),
    })
    expect(await screen.findByText("Data source 'nope' not found")).toBeTruthy()
    expect(screen.getByText('The dataset could not be loaded')).toBeTruthy()
})
