import { fireEvent, screen } from '@testing-library/react'
import { expect, test } from 'vitest'
import { FRAME, renderApp } from '../../test/render'

// Shaped as GET /data-sources answers: the templates as written, with itemType, ingestable and licence.
const sources = [
    {
        id: 'chirps3_precipitation_daily',
        name: 'Precipitation (CHIRPS3, daily)',
        variable: 'precip',
        period_type: 'daily',
        units: 'mm',
        source: 'CHIRPS v3',
        license: 'CC-BY-4.0',
        itemType: 'coverage',
        ingestable: true,
        licence: { label: 'CC-BY-4.0', url: null, obligations: ['attribution'] },
    },
    {
        id: 'chirps3_precipitation_daily_anomaly_1991_2020',
        name: 'Precipitation anomaly',
        period_type: 'daily',
        itemType: 'coverage',
        ingestable: false,
        produced_by: 'precipitation_anomaly',
        licence: { label: null, url: null, obligations: [] },
    },
    {
        id: 'broken_plugin',
        name: 'Broken plugin',
        period_type: 'monthly',
        itemType: 'coverage',
        ingestable: false,
        ingestion_error: 'module pkg has no attribute Plugin',
        licence: { label: null, url: null, obligations: [] },
    },
    {
        id: 'overture_divisions',
        name: 'Administrative divisions (Overture Maps)',
        provider: 'overture',
        params: { theme: 'divisions', filters: { subtype: 'county' } },
        license: 'ODbL-1.0',
        itemType: 'feature',
        ingestable: true,
        licence: { label: 'ODbL-1.0', url: null, obligations: ['attribution', 'share-alike'] },
    },
    {
        id: 'district_rainfall',
        name: 'Rainfall by district',
        period_type: 'monthly',
        schema: 'aggregation',
        source: 'Ministry',
        itemType: 'table',
        ingestable: true,
        licence: { label: null, url: null, obligations: [] },
    },
]

const datasets = {
    items: [
        {
            dataset_id: 'chirps3_precipitation_daily',
            source_dataset_id: 'chirps3_precipitation_daily',
            dataset_name: 'Precipitation (CHIRPS3, daily)',
            itemType: 'coverage',
            extent: { temporal: { start: '2024-01-01', end: '2024-03-31' } },
            publication: { status: 'published' },
        },
    ],
}

test('lists what can be fetched, of every kind, and marks what is ingested', async () => {
    renderApp('/data-sources', { ...FRAME, 'GET /data-sources': sources, 'GET /datasets': datasets })
    await screen.findByText('Precipitation (CHIRPS3, daily)')
    // A workflow output is not fetched, so it is not listed; a plugin that fails to load is, to say why.
    expect(screen.queryByText('Precipitation anomaly')).toBeNull()
    expect(screen.getByText('4 of 4')).toBeTruthy()
    expect(screen.getByText('Precipitation (CHIRPS3, daily)').closest('a')?.getAttribute('href')).toBe(
        '/data-sources/chirps3_precipitation_daily',
    )
    expect(screen.getByText('county')).toBeTruthy()
    expect(screen.getByText('ODbL-1.0')).toBeTruthy()
    expect(screen.getByText('Unknown provider')).toBeTruthy()
    expect(await screen.findByText('ingested')).toBeTruthy()

    fireEvent.change(screen.getByPlaceholderText('Name, provider or variable'), { target: { value: 'precip' } })
    expect(screen.getByText('1 of 4')).toBeTruthy()
    expect(screen.queryByText('Rainfall by district')).toBeNull()
})

test('filters by type from the address, and shows the list view', async () => {
    renderApp('/data-sources?type=table', { ...FRAME, 'GET /data-sources': sources, 'GET /datasets': datasets })
    await screen.findByText('Rainfall by district')
    expect(screen.getByText('1 of 4')).toBeTruthy()
    fireEvent.click(screen.getByText('List'))
    expect(screen.getByRole('table')).toBeTruthy()
    expect(screen.getByText('Ministry')).toBeTruthy()
})
