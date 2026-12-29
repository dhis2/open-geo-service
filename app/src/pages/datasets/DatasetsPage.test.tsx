import { cleanup, fireEvent, screen, within } from '@testing-library/react'
import { expect, test } from 'vitest'
import { FRAME, renderApp } from '../../test/render'

const datasets = {
    items: [
        {
            dataset_id: 'chirps3_precipitation_monthly',
            dataset_name: 'Precipitation (CHIRPS3, monthly)',
            itemType: 'coverage',
            period_type: 'monthly',
            extent: { temporal: { start: '2024-01', end: '2024-03' } },
            publication: { status: 'published' },
            links: [{ rel: 'stac', href: '/stac/rasters/chirps3_precipitation_monthly/collection.json' }],
        },
        {
            dataset_id: 'districts',
            dataset_name: 'Districts',
            itemType: 'feature',
            extent: {},
            publication: { status: 'unpublished' },
        },
        {
            dataset_id: 'rain_by_district',
            dataset_name: 'Rain by district',
            itemType: 'table',
            extent: {},
            publication: { status: 'published' },
        },
    ],
}

// What each dataset is comes from its template, as GET /data-sources answers it; the table has none,
// since a pipeline computes it.
const templates = [
    {
        id: 'chirps3_precipitation_monthly',
        itemType: 'coverage',
        ingestable: true,
        ingestion: { plugin: 'open_geo_service.plugins.rasters.chirps3.Chirps3MonthlyPlugin' },
        units: 'mm',
        source: 'CHIRPS v3',
        description: 'Monthly rainfall total\n  over land.',
    },
    { id: 'rain_hotspots', itemType: 'coverage', ingestable: false, generated: true },
    // A feature template names its providers rather than a source.
    { id: 'districts', itemType: 'feature', ingestable: false, providers: [{ name: 'DHIS2' }] },
]
const routes = { ...FRAME, 'GET /datasets': datasets, 'GET /data-sources': templates }
const hotspots = {
    dataset_id: 'rain_hotspots',
    dataset_name: 'Rain hotspots',
    itemType: 'coverage',
    extent: {},
    publication: { status: 'published' },
}

test.each([
    ['primary', ['Precipitation (CHIRPS3, monthly)', 'Districts']],
    ['derived', ['Rain by district', 'Rain hotspots']],
])('filters the %s datasets', async (origin, names) => {
    renderApp(`/datasets?origin=${origin}`, {
        ...FRAME,
        'GET /datasets': { items: [...datasets.items, hotspots] },
        'GET /data-sources': templates,
    })
    await screen.findByText(names[0]!)
    await screen.findByText('Showing 1–2 of 2')
    expect(screen.getAllByRole('heading', { level: 3 }).map((heading) => heading.textContent)).toEqual(names)
    // Tagged when derived; nothing says primary but the filter.
    expect(screen.queryAllByText('derived')).toHaveLength(origin === 'derived' ? 2 : 0)
    expect(screen.queryByText('primary')).toBeNull()
})

test('lists what is being added or failed to be, in the catalog too, until it is a dataset', async () => {
    const [monthly] = datasets.items
    const pending = [
        { id: monthly!.dataset_id, name: monthly!.dataset_name, itemType: 'coverage', status: 'adding' },
        { id: 'rain_normal', name: 'Rain normal', itemType: 'coverage', status: 'failed' },
    ]
    const routes: Record<string, unknown> = {
        ...FRAME,
        'GET /datasets': { items: [], pending },
        'GET /data-sources': [
            { ...templates[0], period_type: 'monthly' },
            { id: 'rain_normal', itemType: 'coverage', ingestable: true, produced_by: 'climate_normal' },
        ],
    }
    renderApp('/datasets', routes)
    const adding = (await screen.findByText('adding')).closest('a')!
    expect(adding.getAttribute('href')).toBe('/datasets/chirps3_precipitation_monthly')
    expect(await within(adding).findByText('monthly')).toBeTruthy()
    const failed = screen.getByText('failed').closest('a')!
    expect(failed.textContent).toContain('Rain normal')
    expect(within(failed).getByText('derived')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Add dataset' }))
    const catalog = within(await screen.findByRole('dialog'))
    expect(await catalog.findByText('adding')).toBeTruthy()
    expect(catalog.getByText('failed')).toBeTruthy()

    // The list asks again while something is being added, whoever started it.
    routes['GET /datasets'] = { items: [monthly], pending: [pending[1]] }
    expect(await screen.findByText('published', undefined, { timeout: 5000 })).toBeTruthy()
    expect(screen.queryByText('adding')).toBeNull()
    expect(catalog.getByText('added')).toBeTruthy()
}, 10_000)

test('leads to the datasets that can be added, but not on a reader', async () => {
    const empty = { ...FRAME, 'GET /datasets': { items: [] }, 'GET /data-sources': templates }
    renderApp('/datasets', empty)
    expect((await screen.findByText('Add the first one')).getAttribute('href')).toBe('/add-dataset')
    fireEvent.click(screen.getByRole('button', { name: 'Add dataset' }))
    expect(await screen.findByText('1 of 1 shown')).toBeTruthy()
    cleanup()

    renderApp('/datasets', { ...empty, 'GET /account': { ...FRAME['GET /account'], actions_closed: 'reader' } })
    expect(await screen.findByText('This instance holds no datasets yet.')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Add dataset' })).toBeNull()
})

test('lists the datasets, filters them by the address, and shows them as a list', async () => {
    renderApp('/datasets?type=raster', routes)
    await screen.findByText('Monthly rainfall total over land.')
    expect(screen.getByText('Showing 1–1 of 1')).toBeTruthy()
    expect(screen.getByText('2024-01 – 2024-03')).toBeTruthy()
    expect(screen.getByText('mm')).toBeTruthy()
    expect(screen.getByText('published')).toBeTruthy()
    expect(screen.getByText('Precipitation (CHIRPS3, monthly)').closest('a')?.getAttribute('href')).toBe(
        '/datasets/chirps3_precipitation_monthly',
    )
    expect(await screen.findByText('Test GeoService')).toBeTruthy()

    fireEvent.click(screen.getByText('List'))
    expect(screen.getByRole('table')).toBeTruthy()
})

test('searches by name, source or variable', async () => {
    renderApp('/datasets', routes)
    await screen.findByText('Districts')
    // Beside a published dataset's STAC collection; an unpublished one and a table have none.
    const thumbnails = [...document.querySelectorAll('img')].map((img) => img.getAttribute('src'))
    expect(thumbnails).toEqual(['/stac/rasters/chirps3_precipitation_monthly/thumbnail.png'])
    const search = within(screen.getByRole('search', { name: 'Search datasets' })).getByRole('searchbox')
    await screen.findByText('Monthly rainfall total over land.')
    fireEvent.change(search, { target: { value: 'dhis2' } })
    expect(screen.getByText('Showing 1–1 of 1')).toBeTruthy()
    expect(screen.queryByText('Precipitation (CHIRPS3, monthly)')).toBeNull()
})

test('says when the datasets cannot be loaded, with the reason the server gave', async () => {
    renderApp('/datasets', {
        ...FRAME,
        'GET /datasets': new Response(JSON.stringify({ detail: 'Store unavailable' }), { status: 503 }),
    })
    expect(await screen.findByText('The datasets could not be loaded')).toBeTruthy()
    expect(screen.getByText('Store unavailable')).toBeTruthy()
})
