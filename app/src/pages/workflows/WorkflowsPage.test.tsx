import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { expect, test } from 'vitest'
import { choose, FRAME, renderApp } from '../../test/render'
import { destinations, inputs, workflows as pipelineWorkflows } from '../pipelines/fixtures'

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
    {
        id: 'chirps_monthly',
        name: 'CHIRPS monthly',
        itemType: 'coverage',
        ingestable: true,
        ingestion: { plugin: 'pkg.Chirps' },
    },
    {
        id: 'chirps_anomaly',
        name: 'CHIRPS anomaly',
        itemType: 'coverage',
        // A recipe makes it ingestable: POST /ingestions runs it.
        ingestable: true,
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
    {
        id: 'broken',
        name: 'Broken',
        itemType: 'coverage',
        ingestable: false,
        ingestion: { plugin: 'pkg.Missing' },
        ingestion_error: 'No module',
    },
    // The template an openEO job writes when it publishes a dataset: no plugin and no workflow.
    { id: 'hotspots', name: 'Hotspots', itemType: 'coverage', ingestable: false, generated: true },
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
            { dataset_id: 'old_output', itemType: 'coverage', extent: {}, publication: { status: 'published' } },
            { dataset_id: 'hotspots', itemType: 'coverage', extent: {}, publication: { status: 'published' } },
        ],
    },
}

test('lists the workflows with what they produce, and the outputs of jobs and of unknown workflows', async () => {
    renderApp('/workflows', {
        ...API,
        'GET /pipelines/workflows': { items: [{ id: 'climate_anomaly', fields: [] }], default: null },
    })
    const anomalyLink = (await screen.findByText('Climate anomaly')).closest('a')
    expect(anomalyLink?.getAttribute('href')).toBe('/workflows/climate_anomaly')
    expect(screen.getByText('Aggregate to CHAP CSV')).toBeTruthy()
    expect(screen.getByText('Exports CHAP CSV')).toBeTruthy()
    expect(screen.getByText('Publishes a dataset')).toBeTruthy()
    // ERA5 anomaly has a template only: a dataset that does not exist is not counted or listed.
    expect(await screen.findByText('1 dataset')).toBeTruthy()
    expect(screen.getByText('Other workflow outputs')).toBeTruthy()
    expect(screen.getByText('Old output').closest('a')?.getAttribute('href')).toBe('/datasets/old_output')
    expect(screen.getByText('Saved by openEO jobs')).toBeTruthy()
    expect(screen.getByText('Hotspots').closest('a')?.getAttribute('href')).toBe('/datasets/hotspots')
    expect(screen.queryByText('Broken')).toBeNull()
    // Only a workflow whose page has the Run form says so.
    expect((await screen.findAllByText('Run here')).map((tag) => tag.closest('a'))).toEqual([anomalyLink])
    expect(screen.getByRole('link', { name: 'Go to openEO Editor' }).getAttribute('href')).toBe('/openeo/')
    expect(screen.getByRole('link', { name: 'processing steps' }).getAttribute('href')).toBe('/processes')
})

test('shows a workflow: its description, parameters, outputs and the recipes that run it', async () => {
    renderApp('/workflows/climate_anomaly', { ...API, 'GET /pipelines/workflows': pipelineWorkflows })
    expect(await screen.findByRole('heading', { name: 'Climate anomaly' })).toBeTruthy()
    expect(screen.getByText('Difference from a climate normal.')).toBeTruthy()
    expect(screen.getByText('Monthly or daily')).toBeTruthy()
    expect(screen.getByText('observed', { selector: 'code' })).toBeTruthy()
    expect(screen.getByText('string or null')).toBeTruthy()
    expect(screen.getByText('null', { selector: 'code' })).toBeTruthy()

    // Produced datasets: those that exist.
    expect((await screen.findByText('CHIRPS anomaly')).closest('a')?.getAttribute('href')).toBe(
        '/datasets/chirps_anomaly',
    )
    expect(screen.queryByText('ERA5 anomaly')).toBeNull()

    // The refresh of the held output, its input linked, with its arguments.
    const output = await screen.findByText('chirps_anomaly')
    expect(output.closest('a')?.getAttribute('href')).toBe('/datasets/chirps_anomaly')
    expect(screen.getByText('chirps_monthly').closest('a')?.getAttribute('href')).toBe('/datasets/chirps_monthly')
    expect(screen.getByText(/"observed_dataset_id": "chirps_monthly"/)).toBeTruthy()
    expect(screen.queryByText('era5_anomaly')).toBeNull()

    expect(screen.getByText('Process graph (JSON)').closest('a')?.getAttribute('href')).toBe(
        '/process_graphs/climate_anomaly',
    )
    // The editor fetches the steps from a full address.
    expect(screen.getByText('View steps in openEO Editor').getAttribute('href')).toBe(
        `/openeo/?process=${encodeURIComponent(`${window.location.origin}/process_graphs/climate_anomaly`)}`,
    )
    // No pipeline can run it, so none is offered, and its Run tab leads to the editor.
    expect(screen.queryByText('Create pipeline')).toBeNull()
    expect(screen.queryByRole('link', { name: 'Go to openEO Editor' })).toBeNull()
    fireEvent.click(screen.getByRole('tab', { name: 'Run' }))
    const panel = screen.getByRole('tabpanel')
    expect(within(panel).getByText(/cannot be run from this page yet/)).toBeTruthy()
    expect(within(panel).getByRole('link', { name: 'Go to openEO Editor' }).getAttribute('href')).toBe(
        '/openeo/?process=climate_anomaly&edit-node=1',
    )
})

test('runs a workflow a pipeline can run, shows its values, and keeps or saves them in a table', async () => {
    // Its interval is optional, as for aggregate_by_features: a dataset with no time axis takes none.
    const aggregate = {
        ...pipelineWorkflows.items[0]!,
        fields: pipelineWorkflows.items[0]!.fields.map((f) => (f.kind === 'interval' ? { ...f, required: false } : f)),
    }
    const fromTable = {
        id: 'values_from_table',
        summary: 'The values a table dataset holds',
        fields: [{ name: 'dataset_id', kind: 'dataset', value_kind: 'string', item_type: 'table', required: true }],
    }
    let runs = 0
    const api = {
        ...API,
        ...inputs,
        // A dataset with no time axis is offered by name alone.
        'GET /datasets': {
            items: [
                ...inputs['GET /datasets'].items,
                {
                    dataset_id: 'elevation',
                    dataset_name: 'Elevation',
                    period_type: null,
                    extent: { temporal: null },
                    itemType: 'coverage',
                    publication: { status: 'published' },
                },
            ],
        },
        'GET /pipelines/workflows': { items: [aggregate, fromTable], default: aggregate.id },
        'GET /pipelines/destinations': destinations,
        'GET /features/districts/names': { names: { D1: 'Bo' } },
        'GET /process_graphs/aggregate_by_features': { ...anomaly, id: 'aggregate_by_features' },
        'GET /process_graphs/values_from_table': { ...anomaly, id: 'values_from_table' },
        // The first run fails, as the server answers a failed process; the second returns the values.
        'POST /result': () =>
            ++runs === 1
                ? new Response(JSON.stringify({ code: 'Internal', message: 'No data for the chosen range' }), {
                      status: 500,
                  })
                : new Response(
                      runs === 2
                          ? 'feature_id,period_start,value\nD1,2025-01-01,3.14159\n"a, b",2025-01-01,2\n'
                          : `feature_id,value\n${Array.from({ length: 12 }, (_, i) => `F${i + 1},${i}`).join('\n')}\n`,
                      { headers: { 'Content-Type': 'text/csv' } },
                  ),
        // The first save is refused, as the server refuses a table another writer keeps.
        'POST /tables': async (request: Request) =>
            ((await request.json()) as { dataset_id: string }).dataset_id === 'rain_piped'
                ? new Response(JSON.stringify({ detail: "table dataset 'rain_piped' is written by pipeline 'p1'" }), {
                      status: 409,
                      headers: { 'Content-Type': 'application/json' },
                  })
                : new Response(JSON.stringify({ status: 'accepted' }), {
                      status: 202,
                      headers: { 'Content-Type': 'application/json', Location: '/ingestions/jobs/save-1' },
                  }),
        'GET /ingestions/jobs/save-1': {
            jobID: 'save-1',
            processID: 'table save',
            status: 'successful',
            createdAt: '2026-12-16T10:00:00Z',
        },
    }
    const requests = renderApp('/workflows/aggregate_by_features?tab=run', api)
    // Offered before any run.
    expect(await screen.findByRole('button', { name: 'Create pipeline' })).toBeTruthy()

    // Nothing runs until the required fields are filled in, and an interval is given whole or not at all.
    fireEvent.change(screen.getByLabelText('From (optional)', { exact: false }), { target: { value: '2025-01-01' } })
    fireEvent.click(screen.getByRole('button', { name: 'Run' }))
    expect((await screen.findAllByText('Required')).length).toBe(2)
    expect(screen.getByText('Give From and To together')).toBeTruthy()
    expect(requests.some((r) => r.call === 'POST /result')).toBe(false)

    fireEvent.change(screen.getByLabelText('To (optional)', { exact: false }), { target: { value: '2025-01-31' } })
    await choose('dataset_id', 'Elevation')
    await choose('dataset_id', 'Rain, monthly (monthly, 2025-01 to 2025-02)')
    await choose('geometries', 'Districts')
    fireEvent.click(screen.getByRole('button', { name: 'Run' }))
    expect(await screen.findByText('No data for the chosen range')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Run' }))

    // The values as a table, the CSV to download.
    expect(await screen.findByText('2 rows.')).toBeTruthy()
    // Numbers to three decimals; text, even text with a comma, as it is.
    expect(screen.getByText('3.142')).toBeTruthy()
    // Each area's name beside its id, from the collection the run aggregated over.
    expect(await screen.findByText('Bo')).toBeTruthy()
    expect(screen.getByText('a, b')).toBeTruthy()
    expect(screen.getByText('Download CSV').closest('a')?.getAttribute('download')).toBe('aggregate_by_features.csv')
    // A collection is loaded by id, as a pipeline loads it, rather than sent as geometry.
    expect(requests.find((r) => r.call === 'POST /result')?.body).toEqual({
        process: {
            process_graph: {
                features_districts: { process_id: 'load_features', arguments: { id: 'districts' } },
                run: {
                    process_id: 'aggregate_by_features',
                    arguments: {
                        dataset_id: 'rain_monthly',
                        geometries: { from_node: 'features_districts' },
                        temporal_extent: ['2025-01-01', '2025-01-31'],
                    },
                },
                save: {
                    process_id: 'save_result',
                    arguments: { data: { from_node: 'run' }, format: 'CSV' },
                    result: true,
                },
            },
        },
    })

    // Saving runs the workflow again on the server, with the run's inputs, and links to the table.
    const saveTo = async (id: string) => {
        fireEvent.change(screen.getByLabelText('Table id', { exact: false }), { target: { value: id } })
        fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    }
    fireEvent.click(screen.getByRole('button', { name: 'Save results to a table' }))
    expect(
        screen.getByText(/its values for 2025-01-01 to 2025-01-31 are replaced and other periods are kept/),
    ).toBeTruthy()
    await saveTo('Rain table')
    expect(await screen.findByText('Lowercase letters, digits, _ and -, starting with a letter')).toBeTruthy()
    await saveTo('rain_piped')
    expect(await screen.findByText("table dataset 'rain_piped' is written by pipeline 'p1'")).toBeTruthy()
    await saveTo('rain_districts')
    expect((await screen.findByText('View the table')).closest('a')?.getAttribute('href')).toBe(
        '/datasets/rain_districts',
    )
    // Closed and opened again, the window still shows the save.
    fireEvent.click(screen.getByRole('button', { name: 'Close' }))
    expect(screen.queryByText('View the table')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Save results to a table' }))
    expect(screen.getByText('View the table')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Close' }))
    expect(requests.filter((r) => r.call === 'POST /tables').at(-1)?.body).toEqual({
        dataset_id: 'rain_districts',
        name: null,
        workflow: {
            id: 'aggregate_by_features',
            arguments: { dataset_id: 'rain_monthly', geometries: { from_features: 'districts' } },
        },
        start: '2025-01-01',
        end: '2025-01-31',
    })

    // A dataset with no time axis runs and saves with no interval.
    fireEvent.change(screen.getByLabelText('From (optional)', { exact: false }), { target: { value: '' } })
    fireEvent.change(screen.getByLabelText('To (optional)', { exact: false }), { target: { value: '' } })
    await choose('dataset_id', 'Elevation')
    fireEvent.click(screen.getByRole('button', { name: 'Run' }))
    await waitFor(() => expect(requests.filter((r) => r.call === 'POST /result').length).toBe(3))
    const elevationRun = requests.filter((r) => r.call === 'POST /result').at(-1)?.body as {
        process: { process_graph: { run: { arguments: unknown } } }
    }
    expect(elevationRun.process.process_graph.run.arguments).toEqual({
        dataset_id: 'elevation',
        geometries: { from_node: 'features_districts' },
    })
    // A longer result opens with its first rows.
    expect(await screen.findByText('The first 10 of 12 rows; the CSV holds them all.')).toBeTruthy()
    expect(screen.queryByText('F11')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Show more' }))
    expect(screen.getByText('12 rows.')).toBeTruthy()
    expect(screen.getByText('F12')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Save results to a table' }))
    expect(screen.getByText(/all its values are replaced, as no dates were given/)).toBeTruthy()
    await saveTo('heights')
    await waitFor(() =>
        expect(requests.filter((r) => r.call === 'POST /tables').at(-1)?.body).toEqual({
            dataset_id: 'heights',
            name: null,
            workflow: {
                id: 'aggregate_by_features',
                arguments: { dataset_id: 'elevation', geometries: { from_features: 'districts' } },
            },
            start: null,
            end: null,
        }),
    )

    // A pipeline's form opens with the inputs bound; each of its runs gives the interval.
    fireEvent.click(screen.getByRole('button', { name: 'Create pipeline' }))
    expect(await screen.findByText('Elevation')).toBeTruthy()
    expect(screen.getByText('Districts')).toBeTruthy()
    expect((screen.getByPlaceholderText('Supplied by each run') as HTMLInputElement).value).toBe('')

    // A workflow that reads a table runs too, but its values are in a table already.
    cleanup()
    renderApp('/workflows/values_from_table?tab=run', api)
    expect(await screen.findByRole('button', { name: 'Run' })).toBeTruthy()
    expect(screen.queryByText('Create pipeline')).toBeNull()
})

test('asks a visitor to sign in to run a workflow, where authentication is on', async () => {
    renderApp('/workflows/aggregate_by_features?tab=run', {
        ...API,
        'GET /account': {
            authentication: true,
            signed_in: false,
            name: null,
            tier: 'public',
            actions_closed: 'sign-in',
        },
        'GET /pipelines/workflows': pipelineWorkflows,
        'GET /process_graphs/aggregate_by_features': { ...anomaly, id: 'aggregate_by_features' },
    })
    expect(await screen.findByText('to run this workflow.', { exact: false })).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Run' })).toBeNull()
    expect(screen.queryByText('Create pipeline')).toBeNull()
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
