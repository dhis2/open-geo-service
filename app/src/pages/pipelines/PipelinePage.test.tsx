import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { expect, test } from 'vitest'
import { FRAME, renderApp } from '../../test/render'
import { datasets, pipeline, run } from './fixtures'

const ROUTES = {
    ...FRAME,
    'GET /pipelines/rain-to-dhis2': pipeline,
    'GET /pipelines/rain-to-dhis2/runs': { items: [run] },
    'GET /automation/graph': {},
    'GET /datasets': datasets,
}

const sent = (requests: { call: string; body: unknown }[], call: string) => requests.find((r) => r.call === call)

test('shows the definition, checks, dry run and runs, and runs the actions on them', async () => {
    const routes: Record<string, unknown> = {
        ...ROUTES,
        'POST /pipelines/rain-to-dhis2/validate': pipeline.validation,
        'POST /pipelines/rain-to-dhis2/dry-run': pipeline.dry_run,
        'POST /pipelines/rain-to-dhis2/mode/paused': pipeline,
        'POST /pipelines/rain-to-dhis2/runs': run,
        'POST /pipelines/rain-to-dhis2/runs/r1/deliver': run,
    }
    const requests = renderApp('/pipelines/rain-to-dhis2', routes)
    expect(await screen.findByRole('heading', { name: 'Rain to DHIS2' })).toBeTruthy()
    const flow = screen.getByRole('list', { name: 'Pipeline flow' })
    expect(flow.textContent).toBe('Workflowaggregate_by_featuresRunsafter each updateDestinationDHIS2Deliverydry run')
    // The definition, with the destination's names beside the stored ids.
    expect(screen.getByText('OGS test')).toBeTruthy()
    expect(screen.getByText("'rain_monthly' has no sync schedule", { selector: 'dd' })).toBeTruthy()
    expect(screen.getByText('every check passed', { exact: false })).toBeTruthy()
    // The dry run: its counts, the destination's verdict, and a sample with names.
    expect(screen.getByText('submitted 4, would import 0, would update 4, ignored 0')).toBeTruthy()
    expect(screen.getByText('Bo').getAttribute('title')).toBe('ImspTQPwCqd')
    // It passed, but not for the bindings last validated, so it no longer approves them.
    expect(screen.getByText('stale')).toBeTruthy()

    fireEvent.click(screen.getByText('Re-check'))
    await waitFor(() => expect(sent(requests, 'POST /pipelines/rain-to-dhis2/validate')).toBeTruthy())

    // A dry run starts from the coverage of the dataset the pipeline reads.
    const dryRun = document.getElementById('dry-run')!
    await waitFor(() => expect(within(dryRun).getByDisplayValue('2025-02-28')).toBeTruthy())
    expect(within(dryRun).getByDisplayValue('2025-01-01')).toBeTruthy()
    fireEvent.click(within(dryRun).getByText('Run dry run'))
    await waitFor(() =>
        expect(sent(requests, 'POST /pipelines/rain-to-dhis2/dry-run')?.body).toEqual({
            start: '2025-01-01',
            end: '2025-02-28',
        }),
    )

    // Going live needs a dry run that approves the current bindings.
    expect(screen.getByText('Go live').closest('button')?.disabled).toBe(true)
    fireEvent.click(screen.getByText('Pause'))
    await waitFor(() => expect(sent(requests, 'POST /pipelines/rain-to-dhis2/mode/paused')).toBeTruthy())

    // The run is held; its job finished, so it can be delivered by hand.
    expect(await screen.findByText('held')).toBeTruthy()
    expect(screen.getByText('by Ada').closest('[title]')?.getAttribute('title')).toBe('operator')
    expect(screen.getByText('job-0001').getAttribute('title')).toBe('openEO job job-0001aaaa')
    fireEvent.click(screen.getByText('Deliver'))
    await waitFor(() => expect(sent(requests, 'POST /pipelines/rain-to-dhis2/runs/r1/deliver')).toBeTruthy())

    // The next reload finds the dry run approving: its result stays open for the reader.
    routes['GET /pipelines/rain-to-dhis2'] = { ...pipeline, approved: true }
    fireEvent.click(screen.getByText('Run once'))
    expect(await within(dryRun).findByText('passed')).toBeTruthy()
    expect((dryRun as HTMLDetailsElement).open).toBe(true)
    await waitFor(() =>
        expect(sent(requests, 'POST /pipelines/rain-to-dhis2/runs')?.body).toEqual({
            start: '2025-01-01',
            end: '2025-02-28',
            mode: 'dry_run',
        }),
    )
    // Each change reloads the pipeline.
    expect(requests.filter((r) => r.call === 'GET /pipelines/rain-to-dhis2').length).toBeGreaterThan(1)
})

test('deletes the pipeline once the confirmation is ticked, then returns to the list', async () => {
    const requests = renderApp('/pipelines/rain-to-dhis2', {
        ...ROUTES,
        'DELETE /pipelines/rain-to-dhis2': () => new Response(null, { status: 204 }),
        'GET /pipelines': { kind: 'PipelineList', items: [] },
    })
    await screen.findByRole('heading', { name: 'Rain to DHIS2' })
    const button = screen.getByText('Delete pipeline').closest('button')!
    expect(button.disabled).toBe(true)
    fireEvent.click(screen.getByLabelText('I understand'))
    fireEvent.click(button)
    expect(await screen.findByText('No pipelines yet')).toBeTruthy()
    expect(sent(requests, 'DELETE /pipelines/rain-to-dhis2')).toBeTruthy()
})

test('says why a refused action was refused', async () => {
    renderApp('/pipelines/rain-to-dhis2', {
        ...ROUTES,
        'POST /pipelines/rain-to-dhis2/mode/paused': new Response(
            JSON.stringify({ detail: 'Pipeline validation failed: destination: unreachable' }),
            { status: 409 },
        ),
    })
    fireEvent.click(await screen.findByText('Pause'))
    expect(await screen.findByText('Pipeline validation failed: destination: unreachable')).toBeTruthy()
})
