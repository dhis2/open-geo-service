import { readFileSync } from 'node:fs'
import { expect, onTestFinished, test, vi } from 'vitest'
import { featureTiles, GeoService, rasterStyle } from '.'

const INSTANCE = 'https://geoservice.example/nepal'

test('reads datasets, features and raster values from an instance, sending its headers with every request', async () => {
    const parquet = readFileSync('src/test/districts.parquet')
    const documents: Record<string, unknown> = {
        [`${INSTANCE}/stac/catalog.json`]: { links: [{ rel: 'child', href: './vectors/catalog.json' }] },
        [`${INSTANCE}/stac/vectors/catalog.json`]: {
            id: 'vectors',
            links: [{ rel: 'child', href: './districts/collection.json', title: 'Districts' }],
        },
        [`${INSTANCE}/stac/vectors/districts/collection.json`]: {
            assets: { data: { href: './districts.parquet', type: 'application/vnd.apache.parquet' } },
        },
        // A 3 x 4 raster of two months over 10-14 E, 0-3 N: month m, row r, column c holds 12m + 4r + c.
        [`${INSTANCE}/stac/rasters/rain/collection.json`]: {
            assets: { icechunk: { href: './data.icechunk/' } },
            'cube:variables': { precip: {} },
            'cube:dimensions': { t: { type: 'temporal', values: ['2026-01-01T00:00:00Z', '2026-02-01T00:00:00Z'] } },
        },
    }
    const repository = `${INSTANCE}/stac/rasters/rain/data.icechunk/`
    const sent: [string, string | null][] = []
    const fetch = vi.fn(async (url: string, init?: RequestInit) => {
        const headers = new Headers(init?.headers)
        sent.push([url, headers.get('Authorization')])
        if (url.startsWith(repository)) {
            const file = readFileSync(`src/test/rain.icechunk/${url.slice(repository.length)}`)
            const [, start, end] = /bytes=(\d+)-(\d+)/.exec(headers.get('Range') ?? '') ?? []
            return start
                ? new Response(file.subarray(Number(start), Number(end) + 1), { status: 206 })
                : new Response(file)
        }
        return url.endsWith('.parquet') ? new Response(parquet) : Response.json(documents[url])
    })
    vi.stubGlobal('fetch', fetch)
    onTestFinished(() => void vi.unstubAllGlobals())
    const service = new GeoService(INSTANCE, { headers: { Authorization: 'Bearer reader-token' } })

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
    expect(sent.at(-1)?.[0]).toBe(`${INSTANCE}/stac/vectors/districts/districts.parquet`)
    // A raster's value at a point: the latest month by default, or the month chosen; null for a
    // cell without a value and outside the grid. The repository is opened once.
    const rain = await service.collection(`${INSTANCE}/stac/rasters/rain/collection.json`)
    expect(await service.valueAt(rain, [11.5, 1.5])).toBe(17)
    const january = rasterStyle(rain).dimensions.map((dimension) => ({ ...dimension, index: 0 }))
    expect(await service.valueAt(rain, [11.5, 1.5], january)).toBe(5)
    const opened = sent.length
    expect(await service.valueAt(rain, [13.9, 0.1])).toBeNull()
    expect(await service.valueAt(rain, [9, 1])).toBeNull()
    expect(sent.length - opened).toBe(1)
    expect(sent.filter(([, authorization]) => authorization !== 'Bearer reader-token')).toEqual([])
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
    const parquet = readFileSync('src/test/districts.parquet')
    const BUCKET = 'https://bucket.example/portolan'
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
            ],
        },
        [`${BUCKET}/climate/rainfall/collection.json`]: {
            type: 'Collection',
            'table:columns': [{ name: 'district' }, { name: 'rainfall' }],
            assets: { rows: { href: './rainfall.parquet', type: 'application/vnd.apache.parquet', roles: ['data'] } },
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
    ])
    const districts = await service.dataset('districts')
    expect(featureTiles(districts)).toBe(`${BUCKET}/districts/districts.pmtiles`)
    const features = await service.features(districts)
    expect(features.features[0]).toMatchObject({ type: 'Feature', geometry: { type: expect.any(String) } })
})
