import { afterEach, expect, test, vi } from 'vitest'
import { GeoService, isMappableTable, type Collection } from '..'
import { colorExpression } from '../maplibre'
import { columnMeanings } from './columns'
import { choicesOf, periodsOf, valuesByFeature } from './values'

afterEach(() => {
    vi.unstubAllGlobals()
})

// A per-class table with its own column names, as a table template's schema may declare.
const collection: Collection = {
    'table:columns': [
        { name: 'area', 'ogs:represents': 'collection_id', 'ogs:key': true },
        { name: 'district', 'ogs:represents': 'feature_id', 'ogs:key': true },
        { name: 'month', 'ogs:represents': 'period_start', 'ogs:key': true },
        { name: 'landcover', 'ogs:key': true },
        { name: 'method', 'ogs:key': true },
        { name: 'share', 'ogs:represents': 'value' },
        { name: 'written_at' },
    ],
    links: [{ rel: 'derived_from', href: 'https://geoservice.example/stac/rasters/landcover/collection.json' }],
}
const row = (district: string, month: string, landcover: number, share: number | null) => ({
    area: 'districts',
    district,
    month,
    landcover,
    method: 'share',
    share,
})
const rows = [
    row('D1', '2026-02-01', 10, 0.6),
    row('D1', '2026-01-01', 10, 0.5),
    row('D1', '2026-01-01', 20, 0.2),
    row('D1', '2026-01-01', 30, 0.1),
    row('D2', '2026-01-01', 10, null),
    { ...row('D3', '2026-01-01', 10, 0.9), area: 'regions' },
]

test('finds the columns by what they represent, and the choices among the other key columns', () => {
    const meanings = columnMeanings(collection)
    expect(meanings).toEqual({
        collection_id: 'area',
        feature_id: 'district',
        period_start: 'month',
        values: ['share'],
        choices: ['landcover', 'method'],
    })
    expect(isMappableTable(collection)).toBe(true)
    // A choice is offered only when the rows hold more than one value of it.
    expect(choicesOf(rows, meanings)).toEqual([{ column: 'landcover', values: [10, 20, 30] }])
    expect(periodsOf(rows, meanings).map((p) => p.start)).toEqual(['2026-01-01', '2026-02-01'])
    // A table without a feature column cannot be drawn.
    const national: Collection = {
        'table:columns': [
            { name: 'month', 'ogs:represents': 'period_start' },
            { name: 'total', 'ogs:represents': 'value' },
        ],
    }
    expect(isMappableTable(national)).toBe(false)
    // One without a period, such as elevation per station, is drawn as one period: every row's value.
    const heights: Collection = {
        'table:columns': [
            { name: 'collection_id', 'ogs:represents': 'collection_id', 'ogs:key': true },
            { name: 'feature_id', 'ogs:represents': 'feature_id', 'ogs:key': true },
            { name: 'value', 'ogs:represents': 'value' },
        ],
    }
    const static_ = columnMeanings(heights)
    expect(isMappableTable(heights)).toBe(true)
    const stations = [
        { collection_id: 'stations', feature_id: 'S1', value: 1224 },
        { collection_id: 'stations', feature_id: 'S2', value: 4.7 },
    ]
    expect(periodsOf(stations, static_)).toEqual([])
    expect([...valuesByFeature(stations, static_, { value: 'value', choices: {} })]).toEqual([
        ['S1', 1224],
        ['S2', 4.7],
    ])
})

test('colours the features of one period and class of the first collection, on a scale over every period', async () => {
    // The categorical raster the table was computed from names its classes, by title or name; a
    // code it does not name reads as the code.
    const landcover: Collection = {
        'cube:dimensions': {},
        'cube:variables': {},
        assets: {
            icechunk: {
                href: 'repo',
                'classification:classes': [
                    { value: 10, title: 'Forest' },
                    { value: 30, name: 'cropland' },
                ],
            },
        },
    }
    const fetched = vi.fn((_url: string, _init?: RequestInit) =>
        Promise.resolve(new Response(JSON.stringify(landcover))),
    )
    vi.stubGlobal('fetch', fetched)
    // A row of another collection, left from before the template named this one, is not drawn.
    const service = new GeoService('https://geoservice.example', { headers: { Authorization: 'Bearer t' } })
    const table = await service.tableStyle(collection, rows)
    expect(new Headers(fetched.mock.calls[0]?.[1]?.headers).get('Authorization')).toBe('Bearer t')
    expect(table?.collection).toBe('districts')
    // A slider over the periods, opening on the latest, and a dropdown for the class; one value
    // column and one method offer no choice.
    expect(table?.dimensions.map(({ key, steps, index }) => [key, steps, index])).toEqual([
        ['period', ['2026-01-01', '2026-02-01'], 1],
        ['choice:landcover', ['Forest', 20, 'cropland'], 0],
    ])
    const january = table!.dimensions.map((state) => ({ ...state, index: 0 }))
    const { byFeature, colourOf, range, legend } = table!.values(january)
    expect([...byFeature]).toEqual([['D1', 0.5]])
    expect(range).toEqual([0.5, 0.6])
    // D2's row has no value, so it gets no colour.
    expect([colourOf('D1')?.startsWith('#'), colourOf('D2')]).toEqual([true, null])
    expect(legend.colormap).toHaveLength(32)
    expect(colorExpression('code', byFeature, (v) => `c${v}`, 'none')).toEqual([
        'match',
        ['to-string', ['get', 'code']],
        'D1',
        'c0.5',
        'none',
    ])
    expect(colorExpression('code', new Map(), String, 'none')).toBe('none')
    expect(await service.tableStyle(collection, [])).toBeNull()
})
