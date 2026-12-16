import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { vi } from 'vitest'
import { AppRoutes } from '../app/App'

type Routes = Record<string, unknown | ((request: Request) => unknown)>

/**
 * Renders the app at `path` against a stubbed API: `routes` maps "GET /datasets" to the JSON it
 * answers, or to a function of the request, which may answer later. Any other request answers 404. Returns the
 * requests made, as "METHOD /path?query" strings, with their bodies.
 */
export function renderApp(path: string, routes: Routes) {
    const requests: { call: string; body: unknown }[] = []
    vi.stubGlobal(
        'fetch',
        vi.fn(async (input: Request | string, init?: RequestInit) => {
            const request = typeof input === 'string' ? new Request(new URL(input, 'http://localhost'), init) : input
            const url = new URL(request.url)
            const call = `${request.method} ${url.pathname}${url.search}`
            const text = request.method === 'GET' ? '' : await request.clone().text()
            requests.push({ call, body: text ? JSON.parse(text) : undefined })
            const answer = routes[call] ?? routes[`${request.method} ${url.pathname}`]
            if (answer === undefined) {
                return new Response(JSON.stringify({ detail: `No stub for ${call}` }), { status: 404 })
            }
            const value: unknown = await (typeof answer === 'function' ? answer(request) : answer)
            if (value instanceof Response) {
                return value
            }
            return new Response(JSON.stringify(value), { headers: { 'Content-Type': 'application/json' } })
        }),
    )
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
        <QueryClientProvider client={client}>
            <MemoryRouter initialEntries={[path]}>
                <AppRoutes />
            </MemoryRouter>
        </QueryClientProvider>,
    )
    return requests
}

/** The stubs every page needs: the header's name (the catalog's title) and account. */
export const FRAME = {
    'GET /stac/catalog.json': { type: 'Catalog', id: 'open-geo-service', title: 'Test GeoService', links: [] },
    'GET /info': {
        app_version: '0',
        python_version: '3',
        uvicorn_version: '0',
        role: 'writer',
    },
    'GET /account': { authentication: false, signed_in: false, name: null, tier: 'operator', actions_closed: null },
}

/** Picks `option` in the DHIS2 select labelled `label`. */
export async function choose(label: string, option: string) {
    const field = screen.getByText(label).closest('[data-test="dhis2-uiwidgets-singleselectfield"]')!
    fireEvent.click(field.querySelector('[data-test="dhis2-uicore-select-input"]')!)
    fireEvent.click(await screen.findByText(option, { selector: '[data-test="dhis2-uicore-singleselectoption"] *' }))
}
