import { fireEvent, screen } from '@testing-library/react'
import { expect, test } from 'vitest'
import { FRAME, renderApp } from '../../test/render'

// Shaped as GET /data-sources answers: the templates as written, with itemType, ingestable and license.
const sources = [
    {
        id: 'chirps3_precipitation_daily',
        name: 'Precipitation (CHIRPS3, daily)',
        variable: 'precip',
        period_type: 'daily',
        units: 'mm',
        cell_methods: 'time: sum',
        source: 'CHIRPS v3',
        ingestion: { plugin: 'open_geo_service.plugins.rasters.chirps3.Chirps3DailyPlugin' },
        itemType: 'coverage',
        ingestable: true,
        license: { label: 'CC-BY-4.0', url: null, obligations: ['attribution'] },
    },
    // Its variants, listed with it rather than on their own.
    {
        id: 'chirps3_precipitation_monthly',
        name: 'Precipitation (CHIRPS3, monthly)',
        variant_of: 'chirps3_precipitation_daily',
        period_type: 'monthly',
        ingestion: { plugin: 'open_geo_service.plugins.rasters.chirps3.Chirps3DailyPlugin' },
        cell_methods: 'time: sum',
        source: 'CHIRPS v3',
        itemType: 'coverage',
        ingestable: true,
        license: { label: 'CC-BY-4.0', url: null, obligations: ['attribution'] },
    },
    {
        id: 'chirps3_precipitation_daily_prelim',
        name: 'Precipitation (CHIRPS3, preliminary)',
        variant_of: 'chirps3_precipitation_daily',
        period_type: 'daily',
        ingestion: { plugin: 'open_geo_service.plugins.rasters.chirps3.Chirps3DailyPlugin' },
        cell_methods: 'time: sum',
        source: 'CHIRPS v3',
        itemType: 'coverage',
        ingestable: true,
        license: { label: 'CC-BY-4.0', url: null, obligations: ['attribution'] },
    },
    {
        id: 'rain_daily_anomaly',
        name: 'Precipitation anomaly',
        period_type: 'daily',
        itemType: 'coverage',
        ingestable: true,
        status: 'ready',
        produced_by: {
            workflow: 'climate_anomaly',
            arguments: { observed_dataset_id: 'chirps3_precipitation_daily', variable: 'precip' },
        },
        license: { label: null, url: null, obligations: [] },
    },
    // The template an openEO job writes when it publishes a dataset: no plugin and no workflow.
    {
        id: 'rainfall_hotspots',
        name: 'Rainfall hotspots',
        itemType: 'coverage',
        ingestable: false,
        sync: { kind: 'static' },
        license: { label: null, url: null, obligations: [] },
    },
    {
        id: 'broken_plugin',
        name: 'Broken plugin',
        period_type: 'monthly',
        ingestion: { plugin: 'pkg.Plugin' },
        itemType: 'coverage',
        ingestable: false,
        ingestion_error: 'module pkg has no attribute Plugin',
        license: { label: null, url: null, obligations: [] },
    },
    {
        id: 'overture_divisions',
        name: 'Administrative divisions (Overture Maps)',
        provider: 'overture',
        params: { theme: 'divisions', filters: { subtype: 'county' } },
        itemType: 'feature',
        ingestable: true,
        license: { label: 'ODbL-1.0', url: null, obligations: ['attribution', 'share-alike'] },
    },
    {
        id: 'district_rainfall',
        name: 'Rainfall by district',
        period_type: 'monthly',
        schema: 'aggregation',
        source: 'Ministry',
        itemType: 'table',
        ingestable: true,
        license: { label: null, url: null, obligations: [] },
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

test('lists what can be fetched or derived, of every kind, and marks what is ingested', async () => {
    renderApp('/data-sources', { ...FRAME, 'GET /data-sources': sources, 'GET /datasets': datasets })
    await screen.findByText('Precipitation (CHIRPS3, daily)')
    // Two tabs, each counted: a plugin that fails to load is listed among the fetched, to say why.
    expect(screen.getByText('Fetched (4)')).toBeTruthy()
    expect(screen.getByText('Derived (2)')).toBeTruthy()
    expect(screen.getByText('Showing 1–4 of 4')).toBeTruthy()
    expect(screen.queryByText('Precipitation anomaly')).toBeNull()
    expect(screen.getByText('Precipitation (CHIRPS3, daily)').closest('a')?.getAttribute('href')).toBe(
        '/data-sources/chirps3_precipitation_daily',
    )
    expect(screen.getByText('county')).toBeTruthy()
    expect(screen.getByText('ODbL-1.0')).toBeTruthy()
    expect(screen.getByText('Unknown provider')).toBeTruthy()
    expect(await screen.findByText('Ingested')).toBeTruthy()
    // Variants are named by their period and statistic, or by their name where those match another's.
    expect(screen.getByText('monthly sum').getAttribute('href')).toBe('/data-sources/chirps3_precipitation_monthly')
    expect(screen.getByText('Precipitation (CHIRPS3, preliminary)').closest('p')?.textContent).toContain('Also:')

    // A derived dataset says what produced it in place of a provider, and whether it can be created.
    fireEvent.click(screen.getByText('Derived (2)'))
    const anomaly = screen.getByText('Precipitation anomaly').closest('a')?.textContent
    expect(anomaly).toContain('Produced by the climate_anomaly workflow')
    expect(anomaly).not.toContain('Ready')
    expect(screen.getByText('Rainfall hotspots').closest('a')?.textContent).toContain('Saved by an openEO job')

    // The search filters both tabs and their counts; one left empty says so.
    fireEvent.change(screen.getByPlaceholderText('Name, provider or variable'), { target: { value: 'chirps v3' } })
    expect(screen.getByText('Fetched (1)')).toBeTruthy()
    expect(screen.getByText('Derived (0)')).toBeTruthy()
    expect(screen.getByText('No derived data sources match.')).toBeTruthy()
    // A variant the search finds without the dataset it is a variant of is listed on its own.
    fireEvent.click(screen.getByText('Fetched (1)'))
    fireEvent.change(screen.getByPlaceholderText('Name, provider or variable'), { target: { value: 'monthly' } })
    expect(screen.getByText('Precipitation (CHIRPS3, monthly)').closest('a')?.getAttribute('href')).toBe(
        '/data-sources/chirps3_precipitation_monthly',
    )
})

test('filters by type from the address, and shows the list view', async () => {
    renderApp('/data-sources?type=table', { ...FRAME, 'GET /data-sources': sources, 'GET /datasets': datasets })
    await screen.findByText('Rainfall by district')
    expect(screen.getByText('Showing 1–1 of 1')).toBeTruthy()
    fireEvent.click(screen.getByText('List'))
    expect(screen.getByRole('table')).toBeTruthy()
    expect(screen.getByText('Ministry')).toBeTruthy()
})
