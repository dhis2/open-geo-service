import { screen } from '@testing-library/react'
import { expect, test } from 'vitest'
import { FRAME, renderApp } from '../../test/render'

const anomaly = {
    id: 'climate_anomaly',
    summary: 'Difference from a climate normal.',
    description: 'Subtracts the normal from each period.\n\n* Monthly or daily\n* Any variable',
    parameters: [
        { name: 'observed_dataset_id', description: 'The `observed` dataset', schema: { type: 'string' } },
        { name: 'variable', optional: true, default: null, schema: [{ type: 'string' }, { type: 'null' }] },
    ],
    process_graph: {
        load: { process_id: 'load_collection', arguments: { id: { from_parameter: 'observed_dataset_id' } } },
        diff: { process_id: 'subtract', arguments: { x: { from_node: 'load' } } },
        save: { process_id: 'save_result', arguments: { data: { from_node: 'diff' }, format: 'Zarr' }, result: true },
    },
    links: [],
}

const chapExport = {
    id: 'aggregate_to_chap_csv',
    summary: null,
    description: null,
    parameters: [],
    process_graph: { save: { process_id: 'save_result', arguments: { format: 'chapcsv' }, result: true } },
    links: [],
}

const dataSources = [
    { id: 'chirps_monthly', name: 'CHIRPS monthly', itemType: 'coverage', ingestable: true },
    {
        id: 'chirps_anomaly',
        name: 'CHIRPS anomaly',
        itemType: 'coverage',
        ingestable: false,
        produced_by: {
            workflow: 'climate_anomaly',
            arguments: { observed_dataset_id: 'chirps_monthly' },
            refresh_on: 'observed_dataset_id',
        },
    },
    {
        id: 'era5_anomaly',
        name: 'ERA5 anomaly',
        itemType: 'coverage',
        ingestable: false,
        produced_by: 'climate_anomaly',
    },
    { id: 'old_output', name: 'Old output', itemType: 'coverage', ingestable: false, produced_by: 'retired_workflow' },
    // A plugin that cannot be loaded is a fetched data source, not a workflow output.
    { id: 'broken', name: 'Broken', itemType: 'coverage', ingestable: false, ingestion_error: 'No module' },
    { id: 'districts', name: 'Districts', itemType: 'feature', ingestable: true },
]

const API = {
    ...FRAME,
    'GET /process_graphs': { processes: [chapExport, anomaly], links: [] },
    'GET /process_graphs/climate_anomaly': anomaly,
    'GET /data-sources': dataSources,
    'GET /datasets': {
        items: [
            { dataset_id: 'chirps_monthly', itemType: 'coverage', extent: {}, publication: { status: 'published' } },
            { dataset_id: 'chirps_anomaly', itemType: 'coverage', extent: {}, publication: { status: 'published' } },
        ],
    },
    'GET /automation/recipes': [
        {
            output: 'chirps_anomaly',
            workflow: 'climate_anomaly',
            arguments: { observed_dataset_id: 'chirps_monthly' },
            refresh_on: 'observed_dataset_id',
            input: 'chirps_monthly',
        },
        // Its output is not held, so nothing refreshes it yet.
        {
            output: 'era5_anomaly',
            workflow: 'climate_anomaly',
            arguments: { observed_dataset_id: 'era5' },
            refresh_on: 'observed_dataset_id',
            input: 'era5',
        },
    ],
}

test('lists the workflows with what they produce, and the outputs of unknown workflows', async () => {
    renderApp('/workflows', API)
    const anomalyLink = (await screen.findByText('Climate anomaly')).closest('a')
    expect(anomalyLink?.getAttribute('href')).toBe('/workflows/climate_anomaly')
    expect(screen.getByText('Aggregate to CHAP CSV')).toBeTruthy()
    expect(screen.getByText('Exports CHAP CSV')).toBeTruthy()
    expect(screen.getByText('Publishes a dataset')).toBeTruthy()
    expect(screen.getByText('2 datasets')).toBeTruthy()
    expect(screen.getByText('Other workflow outputs')).toBeTruthy()
    expect(screen.getByText('Old output')).toBeTruthy()
    expect(screen.queryByText('Broken')).toBeNull()
})

test('shows a workflow: its description, parameters, outputs and the recipes that run it', async () => {
    const requests = renderApp('/workflows/climate_anomaly', API)
    expect(await screen.findByRole('heading', { name: 'Climate anomaly' })).toBeTruthy()
    expect(screen.getByText('Difference from a climate normal.')).toBeTruthy()
    expect(screen.getByText('Monthly or daily')).toBeTruthy()
    expect(screen.getByText('observed', { selector: 'code' })).toBeTruthy()
    expect(screen.getByText('string or null')).toBeTruthy()
    expect(screen.getByText('null', { selector: 'code' })).toBeTruthy()

    // Produced datasets: linked when held.
    expect((await screen.findByText('CHIRPS anomaly')).closest('a')?.getAttribute('href')).toBe(
        '/datasets/chirps_anomaly',
    )
    expect(screen.getByText('ERA5 anomaly').closest('a')).toBeNull()

    // The refresh of the held output, its input linked, with its arguments.
    const output = await screen.findByText('chirps_anomaly')
    expect(output.closest('a')?.getAttribute('href')).toBe('/datasets/chirps_anomaly')
    expect(screen.getByText('chirps_monthly').closest('a')?.getAttribute('href')).toBe('/datasets/chirps_monthly')
    expect(screen.getByText(/"observed_dataset_id": "chirps_monthly"/)).toBeTruthy()
    expect(screen.queryByText('era5_anomaly')).toBeNull()

    expect(screen.getByText('Process graph (JSON)').closest('a')?.getAttribute('href')).toBe(
        '/process_graphs/climate_anomaly',
    )
    expect(requests.map((r) => r.call)).toContain('GET /automation/recipes')
})

test('says when a workflow does not exist, with the reason the server gave', async () => {
    renderApp('/workflows/nope', {
        ...API,
        'GET /process_graphs/nope': new Response(JSON.stringify({ detail: "Process graph 'nope' not found" }), {
            status: 404,
        }),
    })
    expect(await screen.findByText('The workflow could not be loaded')).toBeTruthy()
    expect(screen.getByText("Process graph 'nope' not found")).toBeTruthy()
})
