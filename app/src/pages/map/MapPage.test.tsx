import { readFileSync } from 'node:fs'
import { act, cleanup, fireEvent, screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, test, vi } from 'vitest'
import { FRAME, renderApp } from '../../test/render'

// jsdom has no WebGL, so MapLibre, the GeoZarr layer and the Icechunk reader are stand-ins that
// record what the page asks of them.
const drawn = vi.hoisted(() => ({
    mapOptions: [] as Record<string, unknown>[],
    layers: [] as { id: string }[],
    sources: [] as string[],
    zarr: [] as Record<string, unknown>[],
    opened: [] as [string, unknown][],
    sourceSpecs: [] as Record<string, unknown>[],
    errorHandlers: [] as ((event: unknown) => void)[],
    styles: [] as unknown[],
    paint: [] as [string, string, unknown][],
}))

vi.mock('maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url', () => ({ default: 'worker.js' }))
vi.mock('pmtiles', () => ({
    Protocol: class {
        tile = () => undefined
    },
}))
vi.mock('maplibre-gl', () => {
    class FakeMap {
        constructor(options: Record<string, unknown>) {
            drawn.mapOptions.push(options)
        }
        on(event: string, handler: unknown) {
            if (event === 'error' && typeof handler === 'function') {
                drawn.errorHandlers.push(handler as (event: unknown) => void)
            }
            return this
        }
        setStyle(style: unknown) {
            drawn.styles.push(style)
        }
        once(event: string, callback: () => void) {
            if (event === 'load') {
                setTimeout(callback, 0)
            }
            return this
        }
        addLayer(layer: { id: string }) {
            drawn.layers.push(layer)
        }
        addSource(id: string, source: Record<string, unknown>) {
            drawn.sources.push(id)
            drawn.sourceSpecs.push(source)
        }
        getLayer(id: string) {
            return drawn.layers.find((layer) => layer.id === id)
        }
        removeLayer(id: string) {
            drawn.layers = drawn.layers.filter((layer) => layer.id !== id)
        }
        getSource(id: string) {
            return drawn.sources.includes(id) ? {} : undefined
        }
        removeSource(id: string) {
            drawn.sources = drawn.sources.filter((source) => source !== id)
        }
        getStyle() {
            return { layers: [] }
        }
        moveLayer() {}
        setPaintProperty(layer: string, property: string, value: unknown) {
            drawn.paint.push([layer, property, value])
        }
        setProjection() {}
        getCanvas() {
            return { style: {} }
        }
        remove() {}
    }
    return { Map: FakeMap, Popup: class {}, addProtocol: () => undefined, setWorkerUrl: () => undefined }
})
vi.mock('@carbonplan/zarr-layer', () => ({
    ZarrLayer: class {
        id: string
        constructor(options: Record<string, unknown> & { id: string }) {
            this.id = options.id
            drawn.zarr.push(options)
        }
        setSelector() {
            return Promise.resolve()
        }
    },
}))
vi.mock('icechunk-js', () => ({
    IcechunkStore: {
        open: (href: string, options: unknown) => {
            drawn.opened.push([href, options])
            return Promise.resolve({})
        },
    },
}))

beforeEach(() => {
    drawn.mapOptions = []
    drawn.layers = []
    drawn.sources = []
    drawn.zarr = []
    drawn.opened = []
    drawn.sourceSpecs = []
    drawn.errorHandlers = []
    drawn.styles = []
    drawn.paint = []
})

// The catalog as GeoService writes it: each document names its children relative to itself.
const catalog = {
    ...FRAME,
    'GET /stac/catalog.json': {
        type: 'Catalog',
        id: 'open-geo-service',
        title: 'Test GeoService',
        links: [
            { rel: 'child', href: './rasters/catalog.json' },
            { rel: 'child', href: './vectors/catalog.json' },
            { rel: 'child', href: './tables/catalog.json' },
        ],
    },
    'GET /stac/rasters/catalog.json': {
        id: 'rasters',
        links: [
            { rel: 'child', href: './chirps3_monthly/collection.json', title: 'Precipitation (CHIRPS3, monthly)' },
            { rel: 'child', href: './landcover/collection.json', title: 'Land cover' },
        ],
    },
    'GET /stac/vectors/catalog.json': {
        id: 'vectors',
        links: [{ rel: 'child', href: './districts/collection.json', title: 'Districts' }],
    },
    'GET /stac/tables/catalog.json': {
        id: 'tables',
        links: [
            { rel: 'child', href: './cover_by_district/collection.json', title: 'Land cover by district' },
            { rel: 'child', href: './national/collection.json', title: 'National totals' },
            { rel: 'child', href: './hidden/collection.json', title: 'Restricted totals' },
        ],
    },
    // Restricted: listed, as a restricted raster is, and says so when chosen.
    'GET /stac/tables/hidden/collection.json': new Response(null, { status: 401 }),
    // A per-class table with its own column names, its key columns described as datacube dimensions.
    'GET /stac/tables/cover_by_district/collection.json': {
        id: 'tables/cover_by_district',
        description: 'Share of each district under each land cover class.',
        providers: [{ name: 'Test GeoService', roles: ['producer'] }],
        renders: { default: { colormap: { 0: '#ffffff', 255: '#006400' } } },
        links: [
            { rel: 'derived_from', href: '../../rasters/landcover/collection.json' },
            { rel: 'derived_from', href: '../../vectors/districts/collection.json' },
            { rel: 'related', href: '../../vectors/districts/collection.json' },
        ],
        'table:columns': [
            { name: 'area' },
            { name: 'district' },
            { name: 'month', type: 'date32[day]' },
            { name: 'class', type: 'int64' },
            { name: 'share', unit: '%' },
        ],
        'table:primary_key': ['area', 'district', 'month', 'class'],
        'table:primary_datetime': 'month',
        'cube:dimensions': {
            district: { type: 'geometry', bbox: [80, 26, 88, 30] },
            month: { type: 'temporal', extent: ['2024-01-01T00:00:00Z', '2024-02-01T00:00:00Z'], step: 'P1M' },
            area: { type: 'other', values: ['districts'] },
            class: { type: 'other', values: [10, 12] },
        },
        'cube:variables': { share: { type: 'data', unit: '%' } },
        assets: { data: { href: './data.parquet', type: 'application/vnd.apache.parquet' } },
    },
    // Without a feature column there is nothing to draw it over, so it is not listed.
    'GET /stac/tables/national/collection.json': {
        id: 'tables/national',
        'cube:dimensions': { month: { type: 'temporal', extent: ['2024-01-01T00:00:00Z', null], step: 'P1M' } },
        'cube:variables': { total: { type: 'data' } },
    },
    'GET /extent': { id: 'npl', name: 'Nepal', bbox: [80, 26, 88, 30] },
}

const chirps = {
    id: 'rasters/chirps3_monthly',
    title: 'Precipitation (CHIRPS3, monthly)',
    description: 'Monthly rainfall total over land.',
    license: 'CC-BY-4.0',
    keywords: ['chirps3_monthly', 'precip'],
    providers: [{ name: 'CHIRPS v3', roles: ['producer'] }],
    assets: { icechunk: { href: './icechunk/repo', type: 'application/vnd.zarr+icechunk', roles: ['data'] } },
    renders: {
        default: { colormap: { 0: '#ffffff', 255: '#0000ff' }, rescale: [[0, 499.7]] },
    },
    'cube:variables': { precip: { type: 'data', unit: 'mm' } },
    'cube:dimensions': {
        x: { type: 'spatial' },
        y: { type: 'spatial' },
        time: { type: 'temporal', extent: ['2024-01-01T00:00:00Z', '2024-05-01T00:00:00Z'], step: 'P1M' },
    },
}

test('lists the published rasters and feature collections from the STAC catalog, grouped by kind', async () => {
    renderApp('/map', catalog)
    expect(await screen.findByText('Select a dataset to visualise it on the map.')).toBeTruthy()
    const groups = [...document.querySelectorAll('optgroup')].map((group) => [
        group.label,
        [...group.querySelectorAll('option')].map((option) => option.textContent),
    ])
    expect(groups).toEqual([
        ['Raster', ['Precipitation (CHIRPS3, monthly)', 'Land cover']],
        ['Vector', ['Districts']],
        ['Table', ['Land cover by district', 'Restricted totals']],
    ])
    // Opened on the instance's extent, not the world.
    expect(drawn.mapOptions[0]?.bounds).toEqual([
        [80, 26],
        [88, 30],
    ])
    // Offline, the base map's style cannot load: the datasets are drawn on a blank map instead.
    act(() => drawn.errorHandlers.forEach((handler) => handler({ error: { message: 'Failed to fetch' } })))
    expect(drawn.styles).toEqual([{ version: 8, sources: {}, layers: [] }])
    expect(screen.getByText('The base map could not be loaded, so the data is drawn without one.')).toBeTruthy()
})

test('opens on the dataset in the address and draws it from its Icechunk repository', async () => {
    renderApp('/map?dataset=chirps3_monthly', {
        ...catalog,
        // Public in the bucket, which does not let anyone read it yet: read from GeoService.
        'GET /datasets/chirps3_monthly': {
            links: [
                { rel: 'stac', href: 'https://bucket.example.org/catalog/rasters/chirps3_monthly/collection.json' },
            ],
        },
        'GET /catalog/rasters/chirps3_monthly/collection.json': new Response('AccessDenied', { status: 403 }),
        'GET /stac/rasters/chirps3_monthly/collection.json': chirps,
    })
    expect(await screen.findByText('CHIRPS v3')).toBeTruthy()
    // The repository is named relative to the collection read, and `main` is what GeoService serves.
    expect(drawn.opened).toEqual([
        [`${window.location.origin}/stac/rasters/chirps3_monthly/icechunk/repo`, { branch: 'main' }],
    ])
    const layer = drawn.zarr[0]
    expect(layer?.variable).toBe('precip')
    // The colours and range the server resolved, and the latest month selected by index.
    expect(layer?.colormap).toEqual(['#ffffff', '#0000ff'])
    expect(layer?.clim).toEqual([0, 499.7])
    expect(layer?.selector).toEqual({ time: { selected: 4, type: 'index' } })
    expect(screen.getByText('2024-05')).toBeTruthy()
    expect(screen.getByText('5 / 5')).toBeTruthy()
    expect(screen.getByText('499.7')).toBeTruthy()
    expect(screen.getByText('(mm)')).toBeTruthy()
    expect(screen.getByText('CC-BY-4.0')).toBeTruthy()
    expect(screen.getByText('Monthly rainfall total over land.')).toBeTruthy()
    expect(screen.getByText('About this dataset').getAttribute('href')).toBe('/datasets/chirps3_monthly')

    fireEvent.change(screen.getByLabelText('Time step'), { target: { value: '1' } })
    expect(screen.getByText('2024-02')).toBeTruthy()
})

test('draws each class of a categorical raster in its own colour, with a legend of classes', async () => {
    const classes = [
        { value: 10, description: 'Cropland', color_hint: 'ffff64' },
        { value: 12, description: 'Tree cover' },
    ]
    // Public in the bucket: the collection and its repository are read from there.
    const bucket = 'https://bucket.example.org/catalog/rasters/landcover'
    renderApp('/map?dataset=landcover', {
        ...catalog,
        'GET /datasets/landcover': { links: [{ rel: 'stac', href: `${bucket}/collection.json` }] },
        'GET /catalog/rasters/landcover/collection.json': {
            ...chirps,
            id: 'rasters/landcover',
            'cube:dimensions': {},
            assets: {
                icechunk: {
                    href: './icechunk/repo',
                    type: 'application/vnd.zarr+icechunk',
                    'classification:classes': classes,
                },
            },
        },
    })
    expect(await screen.findByText('Cropland')).toBeTruthy()
    expect(drawn.opened).toEqual([[`${bucket}/icechunk/repo`, { branch: 'main' }]])
    expect(screen.getByText('Tree cover')).toBeTruthy()
    // One entry per code from the lowest to the highest, each code in the centre of its own.
    expect(drawn.zarr[0]?.clim).toEqual([9.5, 12.5])
    expect((drawn.zarr[0]?.colormap as string[])[0]).toBe('#ffff64')
    expect((drawn.zarr[0]?.colormap as string[]).length).toBe(3)
})

test("draws a feature collection with the instance's style when its collection has none", async () => {
    const districts = {
        id: 'vectors/districts',
        license: 'ODbL-1.0',
        providers: [
            { name: 'Overture Maps Foundation', roles: ['producer', 'licensor'] },
            { name: 'Test GeoService', roles: ['processor'] },
            { name: 'Test GeoService', roles: ['host'] },
        ],
        assets: {
            data: { href: './data.parquet', type: 'application/vnd.apache.parquet' },
            tiles: { href: './tiles.pmtiles', type: 'application/vnd.pmtiles' },
        },
        'table:row_count': 77,
    }
    const requests = renderApp('/map?dataset=districts', {
        ...catalog,
        // Public in the bucket, served on GeoService's own origin, whose collection answers while its
        // style still refuses: GeoService's collection is read instead.
        'GET /datasets/districts': {
            links: [{ rel: 'stac', href: `${window.location.origin}/catalog/vectors/districts/collection.json` }],
        },
        'GET /catalog/vectors/districts/collection.json': {
            ...districts,
            assets: { ...districts.assets, style: { href: './style.json', roles: ['style'] } },
        },
        'GET /catalog/vectors/districts/style.json': new Response(null, { status: 403 }),
        'GET /stac/vectors/districts/collection.json': districts,
        'GET /features/districts/styles/default.json': {
            sources: {
                features: {
                    type: 'vector',
                    url: 'pmtiles://https://bucket.example.org/catalog/vectors/districts/tiles.pmtiles',
                    attribution: '© OpenStreetMap contributors',
                },
            },
            layers: [{ id: 'features-fill' }, { id: 'features-line' }],
        },
    })
    expect(await screen.findByText('77 features. Click one to see its name.')).toBeTruthy()
    expect(requests.some((r) => r.call === 'GET /catalog/vectors/districts/style.json')).toBe(true)
    expect(requests.some((r) => r.call === 'GET /features/districts/styles/default.json')).toBe(true)
    expect(drawn.sources).toEqual(['features'])
    // A style naming the bucket's archive is read from where the collection was, with its attribution.
    expect(drawn.sourceSpecs).toEqual([
        {
            type: 'vector',
            url: `pmtiles://${window.location.origin}/stac/vectors/districts/tiles.pmtiles`,
            attribution: '© OpenStreetMap contributors',
        },
    ])
    expect(drawn.layers.map((layer) => layer.id)).toEqual(['features-fill', 'features-line'])
    // The source is the producer, not the instance that processes and hosts it.
    expect(screen.getByText('Overture Maps Foundation')).toBeTruthy()
    // A feature collection's values have no units.
    expect(screen.queryByText('Units')).toBeNull()
})

test('says why a dataset in the address is not on the map', async () => {
    renderApp('/map?dataset=draft', {
        ...catalog,
        'GET /datasets/draft': { dataset_id: 'draft', links: [] },
    })
    expect(await screen.findByText('Dataset "draft" is not published, so it cannot be shown on the map.')).toBeTruthy()
})

test('choosing a dataset draws it, and choosing none takes it down', async () => {
    renderApp('/map', {
        ...catalog,
        'GET /stac/rasters/chirps3_monthly/collection.json': chirps,
        // Restricted: listed to everyone, readable by its readers only.
        'GET /stac/vectors/districts/collection.json': new Response(null, { status: 401 }),
    })
    await screen.findByText('Select a dataset to visualise it on the map.')
    fireEvent.change(screen.getByLabelText('Dataset'), { target: { value: 'districts' } })
    expect(
        await screen.findByText('This dataset is restricted. Sign in as one of its readers to see it on the map.'),
    ).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Dataset'), { target: { value: 'chirps3_monthly' } })
    await waitFor(() => expect(drawn.layers.map((layer) => layer.id)).toEqual(['zarr-layer']))
    expect(await screen.findByText('About this dataset')).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Dataset'), { target: { value: '' } })
    await waitFor(() => expect(drawn.layers).toEqual([]))
    expect(screen.getByText('Select a dataset to visualise it on the map.')).toBeTruthy()
})

const districts = {
    'GET /stac/vectors/districts/collection.json': {
        id: 'vectors/districts',
        assets: {
            tiles: { href: './tiles.pmtiles', type: 'application/vnd.pmtiles' },
            style: { href: './style.json', roles: ['style'] },
        },
        'table:primary_key': ['code'],
    },
    'GET /stac/vectors/districts/style.json': {
        sources: { features: { type: 'vector', url: 'pmtiles://x' } },
        layers: [{ id: 'features-fill' }, { id: 'features-line' }],
    },
}

test("colours a table's features by their value, and recolours them for the class chosen", async () => {
    // Read from the table's file, as GeoService writes it (zstd), with these rows: D1, D2 and D1 in
    // January for classes 10, 10 and 12 (20, 60, 80 %), and D1 in February for class 10 (30 %).
    const file = readFileSync('src/test/cover_by_district.parquet')
    const landcover = {
        'cube:dimensions': {},
        'cube:variables': { lc: {} },
        assets: {
            icechunk: {
                href: './icechunk/repo',
                type: 'application/vnd.zarr+icechunk',
                'classification:classes': [
                    { value: 10, description: 'Cropland' },
                    { value: 12, description: 'Tree cover' },
                ],
            },
        },
    }
    const requests = renderApp('/map?dataset=cover_by_district', {
        ...catalog,
        // Public in the bucket, served on GeoService's own origin, whose collection answers while its
        // file still refuses: the file is read through GeoService instead.
        'GET /datasets/cover_by_district': {
            links: [
                { rel: 'stac', href: `${window.location.origin}/catalog/tables/cover_by_district/collection.json` },
            ],
        },
        'GET /catalog/tables/cover_by_district/collection.json':
            catalog['GET /stac/tables/cover_by_district/collection.json'],
        'GET /catalog/tables/cover_by_district/data.parquet': new Response(null, { status: 403 }),
        'GET /stac/tables/cover_by_district/data.parquet': () => new Response(file),
        'GET /catalog/rasters/landcover/collection.json': landcover,
        'GET /stac/rasters/landcover/collection.json': landcover,
        ...districts,
    })
    expect(await screen.findByText('Click a feature to see its value.')).toBeTruthy()
    // The latest period, the first class, on a scale over every period of that class.
    expect(screen.getByText('2024-02')).toBeTruthy()
    const fills = () =>
        drawn.paint.filter(([layer, property]) => layer === 'features-fill' && property === 'fill-color')
    const colour = expect.stringMatching(/^#[0-9a-f]{6}$/)
    expect(fills().at(-1)?.[2]).toEqual(['match', ['to-string', ['get', 'code']], 'D1', colour, 'rgba(0, 0, 0, 0)'])
    expect(screen.getByText('20')).toBeTruthy()
    expect(screen.getByText('60')).toBeTruthy()
    expect(screen.getByText('(%)')).toBeTruthy()
    // A class code reads as its name, from the raster the table was computed from.
    const classes = screen.getByLabelText('Class')
    expect([...classes.querySelectorAll('option')].map((option) => option.textContent)).toEqual([
        'Cropland',
        'Tree cover',
    ])
    // An open popup names a value of the choice before, so another choice closes it.
    document.body.insertAdjacentHTML('beforeend', '<div class="feature-popup">D1: 20 %</div>')
    fireEvent.change(classes, { target: { value: '1' } })
    fireEvent.change(screen.getByLabelText('Period'), { target: { value: '0' } })
    // One value is a range of one: drawn in the scale's first colour.
    await waitFor(() => expect(screen.getAllByText('80')).toHaveLength(2))
    expect(document.querySelector('.feature-popup')).toBeNull()
    expect(fills().at(-1)?.[2]).toEqual(['match', ['to-string', ['get', 'code']], 'D1', '#ffffff', 'rgba(0, 0, 0, 0)'])
    // Drawn from the catalog's files alone, so it draws from a bucket as well.
    expect(requests.map(({ call }) => call).filter((call) => call.endsWith('.parquet'))).toEqual([
        'GET /catalog/tables/cover_by_district/data.parquet',
        'GET /stac/tables/cover_by_district/data.parquet',
    ])
    expect(requests.filter(({ call }) => call.startsWith('GET /tables/'))).toEqual([])

    // A table with no period, one value per feature (D1 120 m, D2 840 m), is drawn whole, with
    // nothing to choose.
    cleanup()
    renderApp('/map?dataset=heights', {
        ...catalog,
        ...districts,
        'GET /stac/vectors/districts/style.json': {
            sources: { features: { type: 'vector', url: 'pmtiles://x' } },
            layers: [{ id: 'features-fill' }, { id: 'features-line' }, { id: 'features-point' }],
        },
        'GET /stac/tables/catalog.json': {
            id: 'tables',
            links: [{ rel: 'child', href: './heights/collection.json', title: 'Heights by district' }],
        },
        'GET /stac/tables/heights/collection.json': {
            id: 'tables/heights',
            renders: { default: { colormap: { 0: '#ffffff', 255: '#006400' } } },
            links: [{ rel: 'related', href: '../../vectors/districts/collection.json' }],
            'cube:dimensions': {
                district: { type: 'geometry', bbox: [80, 26, 88, 30] },
                area: { type: 'other', values: ['districts'] },
            },
            'cube:variables': { height: { type: 'data', unit: 'm' } },
            assets: { data: { href: './data.parquet', type: 'application/vnd.apache.parquet' } },
        },
        'GET /stac/tables/heights/data.parquet': () =>
            new Response(readFileSync('src/test/heights_by_district.parquet')),
    })
    expect(await screen.findByText('Click a feature to see its value.')).toBeTruthy()
    expect(fills().at(-1)?.[2]).toEqual([
        'match',
        ['to-string', ['get', 'code']],
        'D1',
        colour,
        'D2',
        colour,
        'rgba(0, 0, 0, 0)',
    ])
    expect(screen.getByText('840')).toBeTruthy()
    expect(screen.queryByLabelText('Period')).toBeNull()
    // Points are drawn as in the table's thumbnail.
    const points = Object.fromEntries(
        drawn.paint.filter(([layer]) => layer === 'features-point').map(([, property, value]) => [property, value]),
    )
    expect(points).toMatchObject({ 'circle-radius': 8, 'circle-stroke-color': '#2f5f2f', 'circle-stroke-width': 1 })
})
