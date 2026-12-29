import { fireEvent, screen, within } from '@testing-library/react'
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

// What each dataset is comes from its template; a computed table has none.
const sources = [
    {
        id: 'chirps3_precipitation_monthly',
        itemType: 'coverage',
        units: 'mm',
        source: 'CHIRPS v3',
        description: 'Monthly rainfall total\n  over land.',
    },
    // A feature template names its providers rather than a source.
    { id: 'districts', itemType: 'feature', providers: [{ name: 'DHIS2' }] },
]
const routes = { ...FRAME, 'GET /datasets': datasets, 'GET /data-sources': sources }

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

test('lists the variants of a dataset with it, from the data sources they were ingested from', async () => {
    const daily = {
        ...datasets.items[0],
        dataset_id: 'chirps3_precipitation_daily',
        dataset_name: 'Precipitation (CHIRPS3, daily)',
        period_type: 'daily',
    }
    const sources = [
        { id: 'chirps3_precipitation_daily', itemType: 'coverage', cell_methods: 'time: sum' },
        {
            id: 'chirps3_precipitation_monthly',
            itemType: 'coverage',
            variant_of: 'chirps3_precipitation_daily',
            cell_methods: 'time: sum',
        },
    ]
    renderApp('/datasets?type=raster', {
        ...FRAME,
        // Two datasets made from a data source in no group are listed apart.
        'GET /datasets': {
            items: [
                datasets.items[0],
                daily,
                { ...daily, dataset_id: 'pop_a', dataset_name: 'Population A', source_dataset_id: 'worldpop' },
                { ...daily, dataset_id: 'pop_b', dataset_name: 'Population B', source_dataset_id: 'worldpop' },
            ],
        },
        'GET /data-sources': sources,
    })
    const variant = await screen.findByText('monthly sum')
    expect(variant.getAttribute('href')).toBe('/datasets/chirps3_precipitation_monthly')
    expect(screen.getByText('Precipitation (CHIRPS3, daily)')).toBeTruthy()
    expect(screen.getByText('Showing 1–3 of 3')).toBeTruthy()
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
