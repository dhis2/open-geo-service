import { fireEvent, screen } from '@testing-library/react'
import { expect, test } from 'vitest'
import { FRAME, renderApp } from '../../test/render'

const datasets = {
    items: [
        {
            dataset_id: 'chirps3_precipitation_monthly',
            dataset_name: 'Precipitation (CHIRPS3, monthly)',
            itemType: 'coverage',
            period_type: 'monthly',
            source: 'CHIRPS v3',
            extent: { temporal: { start: '2024-01', end: '2024-03' } },
            publication: { status: 'published' },
        },
        {
            dataset_id: 'districts',
            dataset_name: 'Districts',
            itemType: 'feature',
            source: 'DHIS2',
            extent: {},
            publication: { status: 'unpublished' },
        },
    ],
}

test('lists the datasets, filters them by the address, and shows them as a list', async () => {
    renderApp('/datasets?type=raster', { ...FRAME, 'GET /datasets': datasets })
    await screen.findByText('Precipitation (CHIRPS3, monthly)')
    expect(screen.getByText('1 of 2')).toBeTruthy()
    expect(screen.getByText('2024-01 – 2024-03')).toBeTruthy()
    expect(screen.getByText('Precipitation (CHIRPS3, monthly)').closest('a')?.getAttribute('href')).toBe(
        '/datasets/chirps3_precipitation_monthly',
    )
    expect(await screen.findByText('Test GeoService')).toBeTruthy()

    fireEvent.click(screen.getByText('List'))
    expect(screen.getByRole('table')).toBeTruthy()
})

test('searches by name, source or variable', async () => {
    renderApp('/datasets', { ...FRAME, 'GET /datasets': datasets })
    await screen.findByText('Districts')
    fireEvent.change(screen.getByPlaceholderText('Name, source or variable'), { target: { value: 'dhis2' } })
    expect(screen.getByText('1 of 2')).toBeTruthy()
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
