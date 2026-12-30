import { fireEvent, screen, within } from '@testing-library/react'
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
        source: 'CHIRPS v3',
        providers: [{ name: 'Climate Hazards Center' }, { name: 'dynamical.org' }],
        ingestion: { plugin: 'open_geo_service.plugins.rasters.chirps3.Chirps3DailyPlugin' },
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
    // Names only its workflow, so nothing here can create it.
    {
        id: 'rain_normal',
        name: 'Precipitation normal',
        itemType: 'coverage',
        ingestable: false,
        status: 'missing_recipe',
        produced_by: 'climate_normal',
        license: { label: null, url: null, obligations: [] },
    },
    // The template an openEO job writes when it publishes a dataset: no plugin and no workflow.
    {
        id: 'rainfall_hotspots',
        name: 'Rainfall hotspots',
        itemType: 'coverage',
        ingestable: false,
        sync: { kind: 'static' },
        generated: true,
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
    // Held, though this reader may only know its name.
    restricted: [{ id: 'overture_divisions', title: 'Administrative divisions (Overture Maps)' }],
}

const routes = { ...FRAME, 'GET /data-sources': sources, 'GET /datasets': datasets }

const names = (within_: HTMLElement) =>
    within(within_)
        .getAllByRole('heading', { level: 3 })
        .map((heading) => heading.textContent)

/** Picks `option` in the catalog's filter labelled `label`. */
async function filter(catalog: HTMLElement, label: string, option: string) {
    const select = within(catalog).getByRole('group', { name: label })
    fireEvent.click(select.querySelector('[data-test="dhis2-uicore-select-input"]')!)
    const options = '[data-test="dhis2-uicore-singleselectoption"] *'
    fireEvent.click(await screen.findByText(option, { selector: options }))
}

test('offers what can be added, with what is held in its place, over the datasets, from the old address of the data sources too', async () => {
    const pending = [
        { id: 'district_rainfall', name: 'Rainfall by district', itemType: 'table', status: 'adding' },
        { id: 'broken_plugin', name: 'Broken plugin', itemType: 'coverage', status: 'failed' },
    ]
    renderApp('/data-sources', { ...routes, 'GET /datasets': { ...datasets, pending } })
    const catalog = await screen.findByRole('dialog')
    // A recipe is listed with its workflow in place of a provider, and one whose plugin fails to
    // load to say why; not a template with no recipe, or one an openEO job wrote.
    const anomaly = (await within(catalog).findByText('Precipitation anomaly')).closest('a')
    expect(anomaly?.getAttribute('href')).toBe('/datasets/rain_daily_anomaly')
    expect(anomaly?.textContent).toContain('Computed by the climate_anomaly workflow')
    expect(anomaly?.textContent).toContain('derived')
    expect(names(catalog)).toEqual([
        'Precipitation (CHIRPS3, daily)',
        'Precipitation anomaly',
        'Broken plugin',
        'Administrative divisions (Overture Maps)',
        'Rainfall by district',
    ])
    expect(within(catalog).getByText('5 of 5 shown')).toBeTruthy()
    // Held, being added or failed: tagged, and still leading to its page. A failed one can be added again.
    const tile = (name: string) => within(catalog).getByText(name).closest('a')!
    expect(tile('Precipitation (CHIRPS3, daily)').textContent).toMatch(/^added/)
    expect(tile('Precipitation (CHIRPS3, daily)').getAttribute('href')).toBe('/datasets/chirps3_precipitation_daily')
    expect(tile('Administrative divisions (Overture Maps)').textContent).toMatch(/^added/)
    expect(tile('Rainfall by district').textContent).toMatch(/^adding/)
    expect(tile('Broken plugin').textContent).toMatch(/^failed/)
    expect(tile('Precipitation (CHIRPS3, daily)').className).toMatch(/added/)
    expect(tile('Rainfall by district').className).toMatch(/adding/)
    expect(tile('Broken plugin').className).not.toMatch(/added|adding/)
    // Part of Datasets in the menu, which has no entry for data sources.
    const menu = within(screen.getByRole('navigation', { name: 'Sections' }))
    expect(menu.getByText('Datasets').getAttribute('aria-current')).toBe('page')
    expect(menu.queryByText('Data sources')).toBeNull()

    const search = within(catalog).getByPlaceholderText('Name, provider or variable')
    fireEvent.change(search, { target: { value: 'ministry' } })
    expect(within(catalog).getByText('1 of 5 shown')).toBeTruthy()
    fireEvent.change(search, { target: { value: 'nowhere' } })
    expect(within(catalog).getByText('No datasets match.')).toBeTruthy()
})

test('filters by provider, type and period, apart from the filters of the list it closes to', async () => {
    const another = { ...sources[6], id: 'wards_rainfall', name: 'Rainfall by ward', source: 'Survey office' }
    renderApp('/datasets?type=raster', { ...routes, 'GET /data-sources': [...sources, another] })
    fireEvent.click(await screen.findByRole('button', { name: 'Add dataset' }))
    const catalog = await screen.findByRole('dialog')
    await within(catalog).findByText('6 of 6 shown')
    await filter(catalog, 'Type', 'table')
    expect(names(catalog)).toEqual(['Rainfall by district', 'Rainfall by ward'])
    await filter(catalog, 'Provider', 'Ministry')
    expect(names(catalog)).toEqual(['Rainfall by district'])
    await filter(catalog, 'Period', 'daily')
    expect(within(catalog).getByText('No datasets match.')).toBeTruthy()
    // By each of the organisations a template names, not by its product.
    await filter(catalog, 'Type', 'All types')
    await filter(catalog, 'Provider', 'dynamical.org')
    expect(names(catalog)).toEqual(['Precipitation (CHIRPS3, daily)'])
    expect(within(catalog).getByText('Climate Hazards Center, dynamical.org')).toBeTruthy()

    fireEvent.click(within(catalog).getByRole('button', { name: 'Close' }))
    expect(screen.queryByRole('dialog')).toBeNull()
    const kind = screen.getByRole('group', { name: 'Type' })
    expect(within(kind).getByText('Raster')).toBeTruthy()
})

test('lists the variants of a dataset on its tile, each with its own state, and alone when only it matches', async () => {
    const daily = { ...sources[0]!, short_name: 'Precipitation' }
    const variant = (id: string, name: string, period_type: string, short_name?: string) => ({
        ...daily,
        id,
        name,
        short_name,
        period_type,
        variant_of: daily.id,
        keywords: ['rainfall'],
    })
    const pending = [{ id: 'chirps3_monthly', name: 'CHIRPS3 monthly', itemType: 'coverage', status: 'adding' }]
    renderApp('/add-dataset', {
        ...FRAME,
        'GET /data-sources': [
            daily,
            variant('chirps3_monthly', 'CHIRPS3 monthly', 'monthly', 'Precipitation (monthly)'),
            variant('chirps3_prelim', 'CHIRPS3 preliminary', 'daily', 'Precipitation'),
            variant('chirps3_pentad', 'CHIRPS3 pentadal', 'pentadal'),
        ],
        'GET /datasets': { ...datasets, pending },
    })
    const catalog = await screen.findByRole('dialog')
    // By short name, or by name where another has the same one or there is none.
    const variants = () => within(catalog).getAllByRole('listitem')
    const monthly = await within(catalog).findByText('Precipitation (monthly)')
    expect(variants().map((item) => item.textContent)).toEqual([
        'Precipitation (monthly)adding',
        'CHIRPS3 preliminary',
        'CHIRPS3 pentadal',
    ])
    expect(monthly.getAttribute('href')).toBe('/datasets/chirps3_monthly')
    expect(names(catalog)).toEqual(['Precipitation (CHIRPS3, daily)'])
    expect(within(catalog).getByText('1 of 1 shown')).toBeTruthy()
    // The tile is the dataset's own, tagged as such, and green only when its variants are added too.
    const card = within(catalog).getByRole('heading', { level: 3 }).closest('a')!
    expect(card.getAttribute('href')).toBe('/datasets/chirps3_precipitation_daily')
    expect(card.textContent).toMatch(/^added/)
    expect(within(card).getByText('daily')).toBeTruthy()
    expect(card.className + card.parentElement!.className).not.toMatch(/added/)

    const search = within(catalog).getByPlaceholderText('Name, provider or variable')
    fireEvent.change(search, { target: { value: 'monthly' } })
    expect(names(catalog)).toEqual(['CHIRPS3 monthly'])
    // By a template's own keywords too, which only the variants have here.
    fireEvent.change(search, { target: { value: 'rainfall' } })
    expect(variants().map((item) => item.textContent)).toEqual(['CHIRPS3 preliminary', 'CHIRPS3 pentadal'])
})
