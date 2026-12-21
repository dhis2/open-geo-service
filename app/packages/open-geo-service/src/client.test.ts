// @vitest-environment node
import { readFileSync } from 'node:fs'
import { expect, onTestFinished, test, vi } from 'vitest'
import { featureTiles, GeoService, rasterStyle } from '.'

const INSTANCE = 'https://geoservice.example/nepal'
const BUCKET = 'https://bucket.example/portolan'
const FIXTURES = new URL('test/', import.meta.url)

test('reads datasets, features and raster values from an instance, sending its headers to the instance only', async () => {
    const parquet = readFileSync(new URL('districts.parquet', FIXTURES))
    const documents: Record<string, unknown> = {
        [`${INSTANCE}/stac/catalog.json`]: { links: [{ rel: 'child', href: './vectors/catalog.json' }] },
        [`${INSTANCE}/stac/vectors/catalog.json`]: {
            id: 'vectors',
            links: [{ rel: 'child', href: './districts/collection.json', title: 'Districts' }],
        },
        [`${INSTANCE}/stac/vectors/districts/collection.json`]: {
            // A public file on a bucket, which must not get the reader's token.
            assets: { data: { href: `${BUCKET}/districts.parquet`, type: 'application/vnd.apache.parquet' } },
        },
        // A 3 x 4 raster of two months over 10-14 E, 0-3 N: month m, row r, column c holds 12m + 4r + c.
        [`${INSTANCE}/stac/rasters/rain/collection.json`]: {
            assets: { icechunk: { href: './data.icechunk/' } },
            'cube:variables': { precip: {} },
            'cube:dimensions': { t: { type: 'temporal', values: ['2026-01-01T00:00:00Z', '2026-02-01T00:00:00Z'] } },
            // A display choice, which hides 5 on the map but is a value.
            renders: { default: { nodata: 5 } },
        },
    }
    const repository = `${INSTANCE}/stac/rasters/rain/data.icechunk/`
    const sent: [string, string | null][] = []
    const fetch = vi.fn(async (url: string, init?: RequestInit) => {
        const headers = new Headers(init?.headers)
        sent.push([url, headers.get('Authorization')])
        if (url.startsWith(repository)) {
            const file = readFileSync(new URL(`rain.icechunk/${url.slice(repository.length)}`, FIXTURES))
            const [, start, end] = /bytes=(\d+)-(\d+)/.exec(headers.get('Range') ?? '') ?? []
            return start
                ? new Response(file.subarray(Number(start), Number(end) + 1), { status: 206 })
                : new Response(file)
        }
        return url.endsWith('.parquet') ? new Response(parquet) : Response.json(documents[url])
    })
    vi.stubGlobal('fetch', fetch)
    onTestFinished(() => void vi.unstubAllGlobals())
    // An app served from the instance names it by a path, read against the page's address.
    vi.stubGlobal('location', { href: 'https://geoservice.example/apps/map/' })
    const service = new GeoService('/nepal', { headers: { Authorization: 'Bearer reader-token' } })
    expect(service.address).toBe(INSTANCE)

    // An instance's address finds its catalog under it, a deployment prefix included.
    const [entry] = await service.datasets()
    expect(entry).toMatchObject({ id: 'districts', title: 'Districts', kind: 'vector' })
    const features = await service.features(await service.dataset('districts'))
    expect(features.features.length).toBeGreaterThan(0)
    expect(features.features[0]).toMatchObject({
        type: 'Feature',
        geometry: { type: expect.any(String) },
        bbox: expect.any(Array),
    })
    expect(sent.at(-1)).toEqual([`${BUCKET}/districts.parquet`, null])
    // A raster's value at a point: the latest month by default or with no month chosen, or the
    // month chosen; null for a cell without a value and outside the grid. The repository is
    // opened once, and again for a month added since.
    const rain = await service.collection(`${INSTANCE}/stac/rasters/rain/collection.json`)
    expect(await service.valueAt(rain, [11.5, 1.5])).toBe(17)
    expect(await service.valueAt(rain, [11.5, 1.5], [])).toBe(17)
    const month = (index: number) => rasterStyle(rain).dimensions.map((dimension) => ({ ...dimension, index }))
    expect(await service.valueAt(rain, [11.5, 1.5], month(0))).toBe(5)
    const opened = sent.length
    expect(await service.valueAt(rain, [13.9, 0.1])).toBeNull()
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
    expect(sent.slice(opened + 1).filter(([url]) => url.endsWith('/repo')).length).toBe(1)
    expect(
        sent.filter(([url, authorization]) => !url.startsWith(BUCKET) && authorization !== 'Bearer reader-token'),
    ).toEqual([])
    // Renewed headers go with every request after, the raster's repository opened again with them.
    service.setHeaders({ Authorization: 'Bearer renewed' })
    await expect(service.dataset('missing')).rejects.toThrow('no published dataset "missing"')
    expect(sent.at(-1)?.[1]).toBe('Bearer renewed')
    const before = sent.length
    expect(await service.valueAt(rain, [10, 3])).toBe(12)
    expect(sent.slice(before).map(([url, authorization]) => [url.startsWith(repository), authorization])).toEqual(
        Array(sent.length - before).fill([true, 'Bearer renewed']),
    )
})

test('lists and reads any Portolan catalog by its files, whatever its layout and asset keys', async () => {
    const parquet = readFileSync(new URL('districts.parquet', FIXTURES))
    const documents: Record<string, unknown> = {
        [`${BUCKET}/catalog.json`]: {
            type: 'Catalog',
            links: [
                { rel: 'child', href: './districts/collection.json', title: 'Districts' },
                { rel: 'child', href: './climate/catalog.json' },
            ],
        },
        [`${BUCKET}/districts/collection.json`]: {
            type: 'Collection',
            'table:primary_geometry': 'geometry',
            assets: {
                'districts.parquet': {
                    href: './districts.parquet',
                    type: 'application/vnd.apache.parquet',
                    roles: ['data'],
                },
                'districts.pmtiles': {
                    href: './districts.pmtiles',
                    type: 'application/vnd.pmtiles',
                    roles: ['visual'],
                },
            },
        },
        [`${BUCKET}/climate/catalog.json`]: {
            type: 'Catalog',
            links: [
                { rel: 'child', href: './rainfall/collection.json', title: 'Rainfall by district' },
                { rel: 'child', href: './elevation/collection.json', title: 'Elevation' },
                { rel: 'child', href: './temperature/collection.json', title: 'Temperature' },
            ],
        },
        [`${BUCKET}/climate/rainfall/collection.json`]: {
            type: 'Collection',
            'table:columns': [{ name: 'district' }, { name: 'rainfall' }],
            // Its key columns as a data cube's dimensions, as Open Geo Service describes a table: still a table.
            'cube:dimensions': { district: { type: 'geometry', bbox: [10, 0, 14, 3] } },
            assets: { rows: { href: './rainfall.parquet', type: 'application/vnd.apache.parquet', roles: ['data'] } },
        },
        // A data cube in Zarr, its items listed in Parquet: still a raster.
        [`${BUCKET}/climate/temperature/collection.json`]: {
            type: 'Collection',
            'cube:dimensions': { t: { type: 'temporal', extent: ['2026-01-01T00:00:00Z', null] } },
            assets: {
                items: { href: './items.parquet', type: 'application/vnd.apache.parquet' },
                zarr: { href: './temperature.zarr', type: 'application/vnd.zarr', roles: ['data'] },
            },
        },
        // A Cloud-Optimized GeoTIFF holds nothing these functions read, so it is not listed.
        [`${BUCKET}/climate/elevation/collection.json`]: {
            type: 'Collection',
            assets: { dem: { href: './dem.tif', type: 'image/tiff; application=geotiff', roles: ['data'] } },
        },
    }
    vi.stubGlobal(
        'fetch',
        vi.fn(async (url: string) =>
            url.endsWith('.parquet') ? new Response(parquet) : Response.json(documents[url]),
        ),
    )
    onTestFinished(() => void vi.unstubAllGlobals())
    const service = new GeoService(`${BUCKET}/catalog.json`)

    expect(await service.datasets()).toEqual([
        { id: 'districts', title: 'Districts', href: `${BUCKET}/districts/collection.json`, kind: 'vector' },
        {
            id: 'rainfall',
            title: 'Rainfall by district',
            href: `${BUCKET}/climate/rainfall/collection.json`,
            kind: 'table',
        },
        {
            id: 'temperature',
            title: 'Temperature',
            href: `${BUCKET}/climate/temperature/collection.json`,
            kind: 'raster',
        },
    ])
    const districts = await service.dataset('districts')
    expect(featureTiles(districts)).toBe(`${BUCKET}/districts/districts.pmtiles`)
    const features = await service.features(districts)
    expect(features.features[0]).toMatchObject({ type: 'Feature', geometry: { type: expect.any(String) } })
})
