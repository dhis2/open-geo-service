import { act, fireEvent, screen, waitFor } from '@testing-library/react'
import { focusManager } from '@tanstack/react-query'
import { expect, test } from 'vitest'
import { FRAME, renderApp } from '../../test/render'
import { destinations, graph, inputs, pipeline, run, workflows } from './fixtures'

/** Picks `option` in the DHIS2 select labelled `label`. */
async function choose(label: string, option: string) {
    const field = screen.getByText(label).closest('[data-test="dhis2-uiwidgets-singleselectfield"]')!
    fireEvent.click(field.querySelector('[data-test="dhis2-uicore-select-input"]')!)
    fireEvent.click(await screen.findByText(option, { selector: '[data-test="dhis2-uicore-singleselectoption"] *' }))
}

const OPTIONS = { options: [{ value: 'LeePHYkZwBk', label: 'Rainfall total', detail: 'number' }] }

test('creates a pipeline from a dataset: its fields come from the server, lookups search the destination', async () => {
    const requests = renderApp('/new-pipeline?dataset=rain_monthly&features=districts', {
        ...FRAME,
        'GET /pipelines/workflows': workflows,
        'GET /pipelines/destinations': destinations,
        ...inputs,
        'POST /pipelines/lookups/dhis2/data_elements': OPTIONS,
        'POST /pipelines': () => new Response(JSON.stringify(pipeline), { status: 201 }),
        'GET /pipelines/rain-to-dhis2': pipeline,
        'GET /pipelines/rain-to-dhis2/runs': { items: [run] },
        'GET /automation/graph': graph,
    })
    expect(await screen.findByText('Configure DHIS2', { exact: false })).toBeTruthy()
    // The dataset and the feature collection the link came with are bound already.
    expect(await screen.findByText('Rain, monthly (monthly, 2025-01 to 2025-02)')).toBeTruthy()
    expect(screen.getByText('Districts (2 features, Polygon)')).toBeTruthy()
    expect(screen.getByPlaceholderText('Supplied by each run')).toBeTruthy()

    fireEvent.click(screen.getByText('Save'))
    expect((await screen.findAllByText('Required')).length).toBeGreaterThan(0)
    expect(requests.some((r) => r.call === 'POST /pipelines')).toBe(false)

    // An id the server keeps for its own lists is refused before saving.
    fireEvent.change(screen.getByLabelText('Id', { exact: false }), { target: { value: 'workflows' } })
    fireEvent.click(screen.getByText('Save'))
    expect(await screen.findByText('Taken by a list under /pipelines; choose another id')).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Id', { exact: false }), { target: { value: 'rain-to-dhis2' } })
    fireEvent.change(screen.getByLabelText('Name', { exact: false }), { target: { value: 'Rain to DHIS2' } })
    await choose('Connection', 'Local DHIS2')
    fireEvent.change(screen.getByLabelText('Data set', { exact: false }), { target: { value: 'N63vVmt2uY0' } })

    // A row's lookup searches with the settings so far, and stores the id it picks.
    const element = screen.getByLabelText('Data element', { exact: false })
    fireEvent.focus(element)
    fireEvent.change(element, { target: { value: 'rain' } })
    fireEvent.mouseDown(await screen.findByText('Rainfall total'))
    const search = requests.find((r) => r.call === 'POST /pipelines/lookups/dhis2/data_elements')
    expect(search?.body).toMatchObject({
        q: 'rain',
        settings: { connection: 'local', data_set: 'N63vVmt2uY0' },
        row: { data_element: 'rain' },
    })
    expect((element as HTMLInputElement).value).toBe('Rainfall total')

    await act(async () => fireEvent.click(screen.getByText('Save')))
    await waitFor(() => expect(requests.some((r) => r.call === 'POST /pipelines')).toBe(true))
    expect(requests.find((r) => r.call === 'POST /pipelines')?.body).toEqual({
        id: 'rain-to-dhis2',
        name: 'Rain to DHIS2',
        workflow: {
            id: 'aggregate_by_features',
            arguments: { dataset_id: 'rain_monthly', geometries: { from_features: 'districts' } },
        },
        destination: {
            plugin: 'dhis2',
            settings: { connection: 'local', data_set: 'N63vVmt2uY0', series: [{ data_element: 'LeePHYkZwBk' }] },
        },
        delivery: { mode: 'dry_run', policy: 'on_update' },
    })
    // Then the new pipeline's page.
    expect(await screen.findByRole('heading', { name: 'Rain to DHIS2' })).toBeTruthy()
})

test('edits a stored pipeline against the revision it read, and shows the checks that refused it', async () => {
    const routes: Record<string, unknown> = {
        ...FRAME,
        'GET /pipelines/workflows': workflows,
        'GET /pipelines/destinations': destinations,
        ...inputs,
        'GET /pipelines/rain-to-dhis2': pipeline,
        'PUT /pipelines/rain-to-dhis2': () =>
            new Response(
                JSON.stringify({
                    detail: {
                        message: 'Pipeline validation failed',
                        checks: {
                            valid: false,
                            checked_at: '2026-12-01T09:00:00+00:00',
                            checks: [
                                { id: 'workflow', status: 'pass', message: 'fine' },
                                { id: 'dhis2_metadata', status: 'fail', message: 'data set not found' },
                            ],
                        },
                    },
                }),
                { status: 422 },
            ),
    }
    const requests = renderApp('/pipelines/rain-to-dhis2/edit', routes)
    // The stored values, with the destination's names for its ids.
    expect(await screen.findByDisplayValue('OGS test')).toBeTruthy()
    expect(screen.getByDisplayValue('Rainfall total')).toBeTruthy()
    expect((screen.getByLabelText('Id', { exact: false }) as HTMLInputElement).readOnly).toBe(true)
    expect(screen.getByText('Edit rain-to-dhis2')).toBeTruthy()

    // Someone else saves meanwhile, and the page reloads the pipeline when it regains focus: the
    // save is still checked against the revision the form opened, so the server can refuse it.
    routes['GET /pipelines/rain-to-dhis2'] = { ...pipeline, revision: 4 }
    act(() => {
        focusManager.setFocused(false)
        focusManager.setFocused(true)
    })
    await waitFor(() =>
        expect(requests.filter((r) => r.call === 'GET /pipelines/rain-to-dhis2').length).toBeGreaterThan(1),
    )
    fireEvent.change(screen.getByLabelText('Name', { exact: false }), { target: { value: 'Renamed' } })
    fireEvent.click(screen.getByText('Save'))
    expect(await screen.findByText('The changes were not saved')).toBeTruthy()
    expect(screen.getByText('data set not found')).toBeTruthy()
    expect(screen.queryByText('fine')).toBeNull()
    expect(requests.find((r) => r.call === 'PUT /pipelines/rain-to-dhis2')?.body).toEqual({
        name: 'Renamed',
        workflow: pipeline.spec.workflow,
        destination: pipeline.spec.destination,
        delivery: { mode: 'dry_run', policy: 'on_update' },
        revision: 3,
    })
})
