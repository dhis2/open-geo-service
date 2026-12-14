import { cleanup, screen, waitFor } from '@testing-library/react'
import { expect, test } from 'vitest'
import { FRAME, renderApp } from '../../test/render'
import { workflows as pipelineWorkflows } from '../pipelines/fixtures'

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
    renderApp('/workflows/climate_anomaly', API)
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
    // No pipeline runs it (GET /pipelines/workflows is not stubbed), so none is offered.
    expect(screen.queryByText('Keep it up to date')).toBeNull()
})

test("offers an operator a pipeline that keeps a workflow's values in a table, unless it reads a table", async () => {
    const aggregate = pipelineWorkflows.items[0]!
    const fromTable = {
        id: 'values_from_table',
        summary: 'The values a table dataset holds',
        fields: [{ name: 'dataset_id', kind: 'dataset', value_kind: 'string', item_type: 'table', required: true }],
    }
    const api = {
        ...API,
        'GET /pipelines/workflows': { items: [aggregate, fromTable], default: aggregate.id },
        'GET /process_graphs/aggregate_by_features': { ...anomaly, id: 'aggregate_by_features' },
        'GET /process_graphs/values_from_table': { ...anomaly, id: 'values_from_table' },
    }
    renderApp('/workflows/aggregate_by_features', api)
    expect((await screen.findByText('Keep it up to date')).closest('a')?.getAttribute('href')).toBe(
        '/new-pipeline?workflow=aggregate_by_features&destination=table',
    )

    cleanup()
    const requests = renderApp('/workflows/values_from_table', api)
    expect(await screen.findByRole('heading', { name: 'Values from table' })).toBeTruthy()
    await waitFor(() => expect(requests.some((r) => r.call === 'GET /pipelines/workflows')).toBe(true))
    await new Promise((resolve) => setTimeout(resolve, 0))
    expect(screen.queryByText('Keep it up to date')).toBeNull()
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
