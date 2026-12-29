import { screen } from '@testing-library/react'
import { expect, test } from 'vitest'
import { FRAME, renderApp } from '../../test/render'
import { globe } from './globe'

const routes = {
    ...FRAME,
    'GET /extent': { name: 'Sierra Leone', bbox: [-13.5, 6.9, -10.1, 10.0] },
    'GET /datasets': {
        items: [
            { dataset_id: 'chirps', dataset_name: 'Precipitation', itemType: 'coverage' },
            { dataset_id: 'districts', dataset_name: 'Districts', itemType: 'feature' },
        ],
        restricted: [],
        pending: [{ id: 'stations', name: 'Stations', itemType: 'feature', status: 'adding' }],
        // One dataset was written before sizes were recorded.
        stored_bytes: 3 * 1024 * 1024,
        unsized: 1,
    },
    'GET /data-sources': [
        { id: 'stations', itemType: 'feature', ingestable: true },
        { id: 'chirps3_precipitation_daily', itemType: 'coverage', ingestable: true },
        { id: 'spi_monthly', itemType: 'coverage', ingestable: false },
        { id: 'districts', itemType: 'feature', ingestable: true },
        { id: 'population_by_district', itemType: 'table', ingestable: true },
    ],
    'GET /process_graphs': { processes: [{ id: 'spi', process_graph: {} }], links: [] },
}

// The figure above a stat's label; the rail has links with the same names, without one.
function stat(label: string): string | null | undefined {
    return screen.getAllByText(label).find((element) => element.previousElementSibling)?.previousElementSibling
        ?.textContent
}

test('counts what the instance holds and describes the instance, with its extent on a globe', async () => {
    renderApp('/', routes)
    expect(await screen.findByText('Sierra Leone')).toBeTruthy()
    expect(stat('Datasets')).toBe('2')
    // Whether or not they are held or being added, but not a template with no recipe.
    expect(stat('Available datasets')).toBe('4')
    expect(stat('Workflows')).toBe('1')
    expect(stat('Data stored')).toBe('At least 3.0 MB')

    expect(screen.getByText('-13.5, 6.9, -10.1, 10.0')).toBeTruthy()
    expect(screen.queryByText('Reader')).toBeNull()
    const map = screen.getByRole('img', { name: 'Map centred on Sierra Leone' })
    expect(map.querySelectorAll('path')).toHaveLength(2)
})

test('says when no extent is configured, and that a reader does not ingest', async () => {
    renderApp('/', {
        ...routes,
        'GET /info': { ...FRAME['GET /info'], role: 'reader' },
        'GET /extent': new Response(JSON.stringify({ detail: 'No extent configured' }), { status: 404 }),
        'GET /datasets': { items: [], restricted: [] },
    })
    expect(await screen.findByText(/No extent configured/)).toBeTruthy()
    expect(await screen.findByText('Reader')).toBeTruthy()
    expect(stat('Data stored')).toBe('0 B')
    expect(screen.getByText(/Data is ingested, synced and scheduled there/)).toBeTruthy()
    expect(screen.queryByRole('img', { name: /Map centred/ })).toBeNull()
})

test('draws no box for an extent wider than the visible face, and no globe for an unusable box', () => {
    expect(globe([-180, -90, 180, 90])?.extent).toBe('')
    expect(globe([10, 0, 5, 1])).toBeNull()
})
