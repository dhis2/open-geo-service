// @vitest-environment node
import { existsSync, readFileSync, statSync } from 'node:fs'
import { expect, onTestFinished, test, vi } from 'vitest'
import { featureTiles, GeoService, rasterStyle, ReadError, type Collection } from '.'

// The published catalog the Python client reads too (tests/test_client.py, CLIM-2346): both
// suites assert expected.json, so the two clients read alike.
const FIXTURE = new URL('../../../../tests/fixtures/published-catalog/', import.meta.url)

type Catalog = {
    root: string
    address: string
    token?: string
    restricted?: string[]
    datasets: unknown[]
    tables?: Record<string, string[]>
    variants?: Record<string, { title: string; period: string | null; statistic: string | null }[]>
    values?: Record<string, { lon_lat: [number, number]; step?: number; value: number | null }[]>
    rows: Record<string, Record<string, unknown[]>>
    features: Record<string, Record<string, unknown[]>>
}
const EXPECTED = JSON.parse(readFileSync(new URL('expected.json', FIXTURE), 'utf8')) as Record<string, Catalog>
const CATALOGS = ['instance', 'portolan'] as const
const instance = EXPECTED.instance!

/**
 * Serves each catalog's folder at its root, refusing a restricted file without the token, and
 * records every request with the Authorization it carried.
 */
function serveFixture(): [string, string | null][] {
    const sent: [string, string | null][] = []
    const fetch = vi.fn(async (url: string, init?: RequestInit) => {
        const headers = new Headers(init?.headers)
        sent.push([url, headers.get('Authorization')])
        const name = CATALOGS.find((catalog) => url.startsWith(`${EXPECTED[catalog]!.root}/`))
        if (!name) {
            return new Response(null, { status: 404 })
        }
        const catalog = EXPECTED[name]!
        const path = url.slice(catalog.root.length + 1)
        if (catalog.restricted?.includes(path) && headers.get('Authorization') !== catalog.token) {
            return Response.json({ detail: 'Sign in to read this dataset' }, { status: 401 })
        }
        const file = new URL(`${name}/${path}`, FIXTURE)
        if (!existsSync(file) || !statSync(file).isFile()) {
            return new Response(null, { status: 404 })
        }
        const body = readFileSync(file)
        if (path.endsWith('.json')) {
            return new Response(body, { headers: { 'Content-Type': 'application/json' } })
        }
        const [, start, end] = /bytes=(\d+)-(\d+)/.exec(headers.get('Range') ?? '') ?? []
        return start ? new Response(body.subarray(Number(start), Number(end) + 1), { status: 206 }) : new Response(body)
    })
    vi.stubGlobal('fetch', fetch)
    onTestFinished(() => void vi.unstubAllGlobals())
    return sent
}

test('reads the published catalog as the Python client does', async () => {
    const sent = serveFixture()
    for (const name of CATALOGS) {
        const expected = EXPECTED[name]!
        const headers = expected.token ? { Authorization: expected.token } : undefined
        const service = new GeoService(expected.address, { headers })

        expect(await service.datasets()).toEqual(expected.datasets)
        for (const [id, titles] of Object.entries(expected.tables ?? {})) {
            const tables = await service.tables(await service.dataset(id))
            expect(tables.map((table) => table.title)).toEqual(titles)
        }
        for (const [id, variants] of Object.entries(expected.variants ?? {})) {
            const found = await service.variants(await service.dataset(id))
            expect(found.map(({ title, period, statistic }) => ({ title, period, statistic }))).toEqual(variants)
        }
        for (const [id, points] of Object.entries(expected.values ?? {})) {
            const raster = await service.dataset(id)
            for (const { lon_lat, step, value } of points) {
                const dimensions = rasterStyle(raster).dimensions.map((state) => ({ ...state, index: step ?? -1 }))
                expect(await service.valueAt(raster, lon_lat, step === undefined ? undefined : dimensions)).toBe(value)
            }
        }
        for (const [id, columns] of Object.entries(expected.rows)) {
            const rows = await service.rows(await service.dataset(id))
            for (const [column, values] of Object.entries(columns)) {
                expect(rows.map((row) => row[column] ?? null)).toEqual(values)
            }
        }
        for (const [id, columns] of Object.entries(expected.features)) {
            const { features } = await service.features(await service.dataset(id))
            expect(features.every((feature) => feature.geometry)).toBe(true)
            for (const [column, values] of Object.entries(columns)) {
                expect(features.map((feature) => feature.properties[column])).toEqual(values)
            }
        }
    }
    // The token went with every request to the instance, and never to the bucket.
    const authorizations = (root: string) => new Set(sent.filter(([url]) => url.startsWith(root)).map(([, a]) => a))
    expect(authorizations(instance.root)).toEqual(new Set([instance.token]))
    expect(authorizations(EXPECTED.portolan!.root)).toEqual(new Set([null]))
    // Without it, a restricted dataset is refused; renewed headers replace the old. An app served
    // from the instance names it by a path, read against the page's address.
    vi.stubGlobal('location', { href: `${new URL(instance.address).origin}/apps/map/` })
    const reader = new GeoService(new URL(instance.address).pathname)
    expect(reader.address).toBe(instance.address)
    const table = await reader.dataset('rain_by_district')
    await expect(reader.rows(table)).rejects.toEqual(new ReadError(401))
    reader.setHeaders({ Authorization: instance.token! })
    expect(await reader.rows(table)).toHaveLength(instance.rows.rain_by_district!.period!.length)
    await expect(reader.dataset('missing')).rejects.toThrow('no published dataset "missing"')
    // A Portolan collection's vector tiles are found by their media type.
    const districts = await new GeoService(EXPECTED.portolan!.address).dataset('districts')
    expect(featureTiles(districts)).toBe(`${EXPECTED.portolan!.root}/districts/districts.pmtiles`)
})

test('leaves out a linked table the server refuses, and throws on any other failure', async () => {
    const raster = { links: [{ rel: 'source_for', href: 'https://geoservice.example/stac/tables/t/collection.json' }] }
    const service = new GeoService('https://geoservice.example')
    for (const [status, expected] of [
        [403, 'left out'],
        [500, 'thrown'],
    ] as const) {
        vi.stubGlobal(
            'fetch',
            vi.fn(async () => new Response(null, { status })),
        )
        const tables = service.tables(raster as Collection)
        if (expected === 'left out') {
            expect(await tables).toEqual([])
        } else {
            await expect(tables).rejects.toEqual(new ReadError(status))
        }
    }
    vi.unstubAllGlobals()
})

test('reads a raster value in one request once its repository is open, and opens it again for a step added since', async () => {
    const sent = serveFixture()
    const service = new GeoService(instance.address, { headers: { Authorization: instance.token! } })
    const rain = await service.dataset('rain')
    const month = (index: number) => rasterStyle(rain).dimensions.map((state) => ({ ...state, index }))

    // With no step chosen on an axis, its latest.
    expect(await service.valueAt(rain, [11.5, 1.5], [])).toBe(17)
    const opened = sent.length
    expect(await service.valueAt(rain, [11.5, 1.5], month(0))).toBe(5)
    expect(await service.valueAt(rain, [9, 1])).toBeNull()
    expect(await service.valueAt(rain, [Number.NaN, 1])).toBeNull()
    expect(sent.length - opened).toBe(1)
    // Many points at once, in their order, with one read of the chunk holding them.
    const read = sent.length
    const points: [number, number][] = [
        [11.5, 1.5],
        [13.9, 0.1],
        [9, 1],
        [10, 3],
    ]
    expect(await service.valuesAt(rain, points)).toEqual([17, null, null, 12])
    expect(sent.length - read).toBe(1)
    expect(await service.valueAt(rain, [11.5, 1.5], month(2))).toBeNull()
    expect(sent.slice(opened).filter(([url]) => url.endsWith('/repo'))).toHaveLength(1)
    // Renewed headers open the repository again with them.
    service.setHeaders({ Authorization: 'Bearer renewed' })
    const before = sent.length
    expect(await service.valueAt(rain, [10, 3])).toBe(12)
    expect(sent.slice(before).every(([, authorization]) => authorization === 'Bearer renewed')).toBe(true)
})
