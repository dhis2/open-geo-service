import { fireEvent, screen, waitFor, within } from '@testing-library/react'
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
        { href: '/zarr/chirps3_monthly', rel: 'zarr', title: 'Zarr store' },
        { href: '/stac/rasters/chirps3_monthly/collection.json', rel: 'stac', title: 'STAC collection' },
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
    ingest: { format_hint: 'YYYY-MM' },
}

const plan = {
    source_dataset_id: 'chirps3_monthly',
    sync_kind: 'temporal',
    action: 'append',
    reason: 'new periods',
    message: 'Two new periods, 2024-04 to 2024-05, are available.',
    target_end_source: 'source',
}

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
    description: 'Every Monday at 06:00 (UTC)',
}

const raster = {
    ...FRAME,
    'GET /datasets/chirps3_monthly': chirps,
    'GET /data-sources/chirps3_monthly': chirpsTemplate,
    'GET /sync/chirps3_monthly/plan': plan,
    'GET /colormaps/blues': { name: 'blues', colors: ['#eff3ff', '#08519c'] },
    'GET /stac/rasters/chirps3_monthly/collection.json': {
        assets: { thumbnail: { href: './thumbnail.png', roles: ['thumbnail'] } },
    },
    'GET /schedules/sync/chirps3_monthly/suggestion': {
        frequency: 'weekly',
        check_time: '06:00',
        weekday: 'mon',
        month_day: 5,
    },
}

test('describes a raster dataset with what its template adds, and syncs it as a job', async () => {
    const requests = renderApp('/datasets/chirps3_monthly', {
        ...raster,
        'GET /schedules': noSchedules,
        'POST /sync/chirps3_monthly': new Response(JSON.stringify({ status: 'accepted', message: 'Sync queued' }), {
            status: 202,
            headers: { Location: '/ingestions/jobs/job-1', 'Content-Type': 'application/json' },
        }),
        'GET /ingestions/jobs/job-1': {
            jobID: 'job-1',
            processID: 'sync',
            status: 'successful',
            createdAt: '2026-12-05T10:00:00Z',
            progress: { message: 'Synced through 2024-05' },
        },
    })
    expect(await screen.findByRole('heading', { name: 'Precipitation (CHIRPS3, monthly)' })).toBeTruthy()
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
    expect(screen.getByText('Fetched from the data source').closest('a')?.getAttribute('href')).toBe(
        '/data-sources/chirps3_monthly',
    )
    expect(screen.getByText('CHIRPS v3').closest('a')?.getAttribute('href')).toBe('https://example.org/chirps')
    expect(screen.getByText('UCSB Climate Hazards Center')).toBeTruthy()
    // Access: the map viewer on the instance, a pipeline in the app, the record's links but itself.
    expect(screen.getByText('Open in map viewer').getAttribute('href')).toBe('/map?dataset=chirps3_monthly')
    expect(screen.getByText('Create pipeline').closest('a')?.getAttribute('href')).toBe(
        '/pipelines/new?dataset=chirps3_monthly',
    )
    expect(screen.getByText('Zarr store').getAttribute('href')).toBe('/zarr/chirps3_monthly')
    expect(screen.queryByText('Dataset detail')).toBeNull()
    // Status and display: the range rule as the template states it, and the scale's name.
    expect(screen.getByText('New periods are added as the source publishes them')).toBeTruthy()
    expect(screen.getByText('p98').getAttribute('title')).toBe('98th percentile')
    expect(screen.getByText('blues')).toBeTruthy()

    expect(await screen.findByText(plan.message)).toBeTruthy()
    fireEvent.change(screen.getByPlaceholderText('YYYY-MM'), { target: { value: '2024-05' } })
    fireEvent.click(screen.getByRole('button', { name: 'Start sync' }))
    expect(await screen.findByText('Synced through 2024-05')).toBeTruthy()
    expect(requests.find((r) => r.call === 'POST /sync/chirps3_monthly')?.body).toEqual({
        end: '2024-05',
        publish: true,
    })
})

test('creates a schedule from the suggestion, as the simple choices', async () => {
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

test('pauses and deletes a stored schedule, opened from the Schedules page', async () => {
    const requests = renderApp('/datasets/chirps3_monthly#schedule', {
        ...raster,
        'GET /schedules': { ...noSchedules, schedules: [weekly] },
        'POST /schedules/sync/chirps3_monthly/pause': { ...weekly, enabled: false },
        'DELETE /schedules/sync/chirps3_monthly': new Response(null, { status: 204 }),
    })
    // The Schedules page's Edit opens the editor at the stored schedule.
    expect(await screen.findByRole('button', { name: 'Save changes' })).toBeTruthy()
    expect(screen.getByText(/next 2026-12-07 06:00 UTC/)).toBeTruthy()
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

test('says why a vector dataset cannot be refreshed, and offers no colour scale', async () => {
    renderApp('/datasets/districts', {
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
    })
    expect(await screen.findByRole('heading', { name: 'Refresh' })).toBeTruthy()
    expect(
        await screen.findByText(
            "This collection cannot be refreshed here: it was fetched by provider 'dhis2', but its data source now names 'overture'.",
        ),
    ).toBeTruthy()
    expect(screen.getByText('Districts', { selector: 'a' }).getAttribute('href')).toBe('/data-sources/districts')
    expect(screen.getByRole('heading', { name: 'Status' })).toBeTruthy()
    expect(screen.queryByText('Colour scale')).toBeNull()
})

test('previews a table dataset computed by a pipeline: each features latest value', async () => {
    renderApp('/datasets/precip_districts', {
        ...FRAME,
        'GET /datasets/precip_districts': {
            ...chirps,
            dataset_id: 'precip_districts',
            source_dataset_id: 'precip_districts',
            dataset_name: 'Precipitation by district',
            itemType: 'table',
            license: 'other',
            license_url: null,
        },
        'GET /data-sources/precip_districts': new Response(JSON.stringify({ detail: 'not found' }), { status: 404 }),
        'GET /tables/precip_districts/latest': {
            dataset_id: 'precip_districts',
            row_count: 4,
            more: 0,
            periods: ['2026-02'],
            unit: 'mm',
            values: [
                {
                    feature_id: 'D1',
                    feature: 'District D1',
                    period: '2026-02',
                    series: 'mean',
                    value: 12.0,
                    coverage: 1,
                },
                {
                    feature_id: 'D2',
                    feature: 'District D2',
                    period: '2026-02',
                    series: 'mean',
                    value: null,
                    coverage: 0.5,
                },
            ],
        },
    })
    expect(await screen.findByRole('heading', { name: 'Latest value of each feature, 2026-02 (mean)' })).toBeTruthy()
    expect(screen.getByText('District D1').getAttribute('title')).toBe('D1')
    expect(screen.getByText('Value (mm)')).toBeTruthy()
    expect(screen.getByText('No value')).toBeTruthy()
    expect(screen.getByText('50%')).toBeTruthy()
    expect(screen.queryByText('Period')).toBeNull()
    expect(screen.getByText('CSV').getAttribute('href')).toBe('/tables/precip_districts/rows?format=csv')
    expect(screen.getByText(/The pipeline that computes this table writes its rows/)).toBeTruthy()
    expect(screen.getByText('Not specified')).toBeTruthy()
    expect(screen.queryByText('Open in map viewer')).toBeNull()
})
