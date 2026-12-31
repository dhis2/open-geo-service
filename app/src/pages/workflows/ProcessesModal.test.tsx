import { fireEvent, render, screen } from '@testing-library/react'
import { expect, test } from 'vitest'
import { FRAME, renderApp } from '../../test/render'
import { Description, descriptionBlocks } from './description'

const process = (id: string, origin: string, summary = `${id} summary`) => ({
    id,
    summary,
    description: summary,
    categories: [],
    parameters: [],
    returns: { description: 'Result.', schema: {} },
    links: [],
    origin,
})

const spi = {
    id: 'spi',
    summary: 'Standardized precipitation index.',
    description:
        'Standardized precipitation index.\n\nUses ``pr`` over a window; see [xclim](https://xclim.readthedocs.io).\n\n' +
        '.. math::\n\n    SPI = \\Phi^{-1}(F(x))\n\n' +
        'Parameters\n----------\npr : DataArray\n    Precipitation.\n\nNotes\n-----\nFitted per month.\n',
    categories: ['climate'],
    parameters: [{ name: 'pr', description: 'Precipitation', schema: { type: 'object', subtype: 'datacube' } }],
    returns: { description: 'The index.', schema: { type: 'object', subtype: 'datacube' } },
    links: [{ href: 'https://xclim.readthedocs.io/spi', title: 'xclim docs' }, { href: 'javascript:alert(1)' }],
    experimental: true,
    origin: 'xclim',
}

const many = Array.from({ length: 30 }, (_, i) => process(`core_${String(i).padStart(2, '0')}`, 'core'))

const API = {
    ...FRAME,
    'GET /processes': {
        processes: [...many, spi, process('amount2rate', 'geoservice'), process('wind_speed', 'earthkit')],
        links: [],
    },
    'GET /processes/spi': spi,
    'GET /process_graphs': {
        processes: [
            {
                id: 'spi_monthly',
                parameters: [],
                links: [],
                process_graph: {
                    reduce: {
                        process_id: 'reduce_dimension',
                        arguments: { reducer: { process_graph: { s: { process_id: 'spi', arguments: {} } } } },
                    },
                },
            },
            { id: 'other', parameters: [], links: [], process_graph: { a: { process_id: 'add', arguments: {} } } },
        ],
        links: [],
    },
}

test('lists the processes by origin, filters them, and pages through them', async () => {
    renderApp('/processes', API)
    await screen.findByText('amount2rate')
    // Over the Workflows page, which the menu marks.
    expect(screen.getByRole('link', { name: 'Workflows' }).getAttribute('aria-current')).toBe('page')
    expect(screen.getByRole('heading', { name: 'Workflows' })).toBeTruthy()
    // GeoService's own first; 24 to a page.
    expect(screen.getByText('Showing 1–24 of 33')).toBeTruthy()
    expect(screen.getAllByText(/ summary$/)[0]?.textContent).toBe('amount2rate summary')
    fireEvent.click(screen.getByText('Next'))
    expect(screen.getByText('Showing 25–33 of 33')).toBeTruthy()

    fireEvent.change(screen.getByPlaceholderText('Name or description'), { target: { value: 'precipitation' } })
    expect(screen.getByText('Showing 1–1 of 1')).toBeTruthy()
    expect(screen.getByText('Climate indicators (xclim)')).toBeTruthy()

    // A process opens in the same window, and the way back keeps the search.
    fireEvent.click(screen.getByText('spi'))
    expect(await screen.findByText('Standardized precipitation index.')).toBeTruthy()
    fireEvent.click(screen.getByText('All processes'))
    expect(await screen.findByText('Showing 1–1 of 1')).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: 'Close' }))
    expect(await screen.findByRole('heading', { name: 'Workflows' })).toBeTruthy()
    expect(screen.queryByRole('heading', { name: 'Processes' })).toBeNull()
})

test('filters by origin from the address', async () => {
    renderApp('/processes?origin=!core', API)
    await screen.findByText('amount2rate')
    expect(screen.getByText('Showing 1–3 of 3')).toBeTruthy()
    expect(screen.queryByText('core_00')).toBeNull()
})

test('shows a process: its description, parameters, return value and the workflows using it', async () => {
    renderApp('/processes/spi', API)
    await screen.findByText('Standardized precipitation index.')
    // The summary leads once; the docstring's first line is not repeated.
    expect(screen.getAllByText('Standardized precipitation index.')).toHaveLength(1)
    expect(screen.getByText('pr', { selector: 'p code' })).toBeTruthy()
    expect(screen.getByText('xclim', { selector: 'a' }).getAttribute('href')).toBe('https://xclim.readthedocs.io')
    // numpydoc: Parameters is shown as the table, Notes as a bold heading, the formula as code.
    expect(screen.queryByText('Precipitation.')).toBeNull()
    expect(screen.getByText('Notes', { selector: 'strong' })).toBeTruthy()
    expect(screen.getByText('SPI = \\Phi^{-1}(F(x))', { exact: false, selector: 'pre code' })).toBeTruthy()
    expect(screen.getByText('Climate indicators (xclim)')).toBeTruthy()
    expect(screen.getByText('experimental')).toBeTruthy()
    expect(screen.getAllByText('datacube')).toHaveLength(2)
    expect(screen.getByText('The index.')).toBeTruthy()

    expect((await screen.findByText('Spi monthly')).closest('a')?.getAttribute('href')).toBe('/workflows/spi_monthly')
    expect(screen.queryByText('Other')).toBeNull()

    expect(screen.getByText('xclim docs').getAttribute('href')).toBe('https://xclim.readthedocs.io/spi')
    expect(screen.queryByText('javascript:alert(1)')).toBeNull()
    expect(screen.getByText('Process description (JSON)').getAttribute('href')).toBe('/processes/spi')
})

test('a description renders as text, never as HTML, and links only to the web', () => {
    const { container } = render(
        <Description
            blocks={descriptionBlocks(
                'Uses ``eq()`` and **bold** <img src=x onerror=alert(1)>; see [docs](https://openeo.org) or ' +
                    '[x](javascript:alert(1)).\n\n* First <item>\n* Second `code`\n\n```\nprint(1)\n\nprint(2)\n```\n\n{"a": 1}',
            )}
        />,
    )
    expect(container.querySelector('img')).toBeNull()
    expect(container.querySelector('p')?.textContent).toBe(
        'Uses eq() and bold <img src=x onerror=alert(1)>; see docs or [x](javascript:alert(1)).',
    )
    expect([...container.querySelectorAll('a')].map((a) => a.getAttribute('href'))).toEqual(['https://openeo.org'])
    expect(container.querySelector('strong')?.textContent).toBe('bold')
    expect([...container.querySelectorAll('li')].map((li) => li.textContent)).toEqual(['First <item>', 'Second code'])
    expect([...container.querySelectorAll('pre')].map((pre) => pre.textContent)).toEqual([
        'print(1)\n\nprint(2)\n',
        '{"a": 1}',
    ])
})
