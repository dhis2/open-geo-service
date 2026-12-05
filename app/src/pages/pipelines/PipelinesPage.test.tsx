import { fireEvent, screen, waitFor } from '@testing-library/react'
import { expect, test } from 'vitest'
import { FRAME, renderApp } from '../../test/render'
import { pipeline, svg } from './fixtures'

const unfed = {
    ...pipeline,
    spec: { ...pipeline.spec, id: 'manual-only', name: null, delivery: { mode: 'paused', policy: 'manual' } },
    inputs: [],
    validation: { ...pipeline.validation, valid: false },
    dry_run: null,
    latest_run: null,
}

test('draws each pipeline as its diagram, lights up a chain, and lists them as a table', async () => {
    const requests = renderApp('/pipelines', {
        ...FRAME,
        'GET /pipelines': { kind: 'PipelineList', items: [pipeline, unfed] },
        'GET /automation/pipelines/rain-to-dhis2/diagram': () =>
            new Response(svg, { headers: { 'Content-Type': 'image/svg+xml' } }),
        'GET /automation/pipelines/manual-only/diagram': () => new Response(null, { status: 204 }),
    })
    expect((await screen.findByText('Rain to DHIS2')).closest('a')?.getAttribute('href')).toBe(
        '/pipelines/rain-to-dhis2',
    )
    expect(screen.getByText('2 configured')).toBeTruthy()
    expect(screen.getByText('manual-only')).toBeTruthy()
    expect(
        screen.getByText('Nothing feeds this pipeline yet: its workflow reads no dataset or feature collection.'),
    ).toBeTruthy()
    expect(screen.getByText('runs on update')).toBeTruthy()

    // The server's drawing, inline: its boxes link to their pages and light up their chain.
    const drawing = await waitFor(() => {
        const found = document.querySelector('.automation-graph')
        expect(found).toBeTruthy()
        return found!
    })
    expect(drawing.querySelector('a')?.getAttribute('href')).toBe('/datasets/rain_monthly')
    fireEvent.pointerEnter(drawing.querySelector('a')!)
    expect(drawing.classList.contains('ag-focus')).toBe(true)
    expect(drawing.querySelector('.ag-edge')?.classList.contains('ag-lit')).toBe(true)
    expect(requests.map((r) => r.call)).toContain('GET /automation/pipelines/manual-only/diagram')

    fireEvent.click(screen.getByText('List'))
    const table = screen.getByRole('table')
    expect(table.textContent).toContain('aggregate_by_features')
    expect(table.textContent).toContain('dry run')
    expect(table.textContent).toContain('on update')
    expect(table.textContent).toContain('valid')
    expect(table.textContent).toContain('invalid')
    expect(table.textContent).toContain('2025-01-01 to 2025-01-31')
    expect(table.textContent).toContain('not yet')
})

test('says when there are no pipelines yet and leads to the create form', async () => {
    renderApp('/pipelines', { ...FRAME, 'GET /pipelines': { kind: 'PipelineList', items: [] } })
    expect(await screen.findByText('No pipelines yet')).toBeTruthy()
    expect(screen.getAllByText('Create pipeline').length).toBeGreaterThan(0)
})
