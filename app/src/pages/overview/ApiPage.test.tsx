import { screen } from '@testing-library/react'
import { expect, test } from 'vitest'
import { FRAME, renderApp } from '../../test/render'

const openapi = {
    paths: {
        '/health': { get: { tags: ['System'], summary: 'Health', description: 'Report liveness.\n\nMore.' } },
        '/datasets/{dataset_id}': {
            get: { tags: ['Datasets'], summary: 'Get Dataset', description: 'Get managed dataset metadata.' },
            parameters: [],
        },
        '/datasets': { get: { tags: ['Datasets'], summary: 'List Datasets' } },
        '/ingestions': {
            post: { tags: ['Ingestions'], summary: 'Create Ingestion', 'x-closed-when-read-only': true },
        },
        '/plugin': { get: { tags: ['Plugin'], summary: 'From A Plugin' } },
    },
}

test('lists the endpoints by group, in order, and marks those a read-only instance closes', async () => {
    const requests = renderApp('/api', {
        ...FRAME,
        'GET /info': { ...FRAME['GET /info'], read_only: true },
        'GET /openapi.json': openapi,
    })
    expect(await screen.findByText('Get managed dataset metadata.')).toBeTruthy()
    expect(requests.map((r) => r.call)).toContain('GET /openapi.json')

    const headings = screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent)
    expect(headings).toEqual(['Datasets', 'Ingestions', 'System', 'Plugin'])
    expect(screen.getByText('What this instance holds, and the metadata for each dataset.')).toBeTruthy()
    // The docstring's first line, else the generated summary; sorted by path.
    expect(screen.getByText('Report liveness.')).toBeTruthy()
    const paths = screen.getAllByText(/^\/datasets/).map((cell) => cell.textContent)
    expect(paths).toEqual(['/datasets', '/datasets/{dataset_id}'])

    expect(screen.getByText(/Endpoints marked/)).toBeTruthy()
    const closed = screen.getAllByText('closed')
    // One in the notice, one beside POST /ingestions.
    expect(closed).toHaveLength(2)
    expect(closed[1]?.closest('tr')?.textContent).toContain('/ingestions')
    expect(screen.getByText('STAC catalogue').closest('a')?.getAttribute('href')).toBe('/stac/catalog.json')
})

test('marks nothing closed on a writable instance', async () => {
    renderApp('/api', { ...FRAME, 'GET /openapi.json': openapi })
    expect(await screen.findByText('/ingestions')).toBeTruthy()
    expect(screen.queryByText('closed')).toBeNull()
})
