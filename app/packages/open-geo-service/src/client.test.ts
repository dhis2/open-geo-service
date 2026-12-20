import { readFileSync } from 'node:fs'
import { expect, onTestFinished, test, vi } from 'vitest'
import { GeoService } from '.'

const INSTANCE = 'https://geoservice.example/nepal'

test('reads a dataset by its id from an instance, sending its headers with every request', async () => {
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
    }
    const sent: [string, string | null][] = []
    const fetch = vi.fn(async (url: string, init?: RequestInit) => {
        sent.push([url, new Headers(init?.headers).get('Authorization')])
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
    expect(sent.map(([, authorization]) => authorization)).toEqual(Array(6).fill('Bearer reader-token'))
    // Renewed headers go with every request after.
    service.setHeaders({ Authorization: 'Bearer renewed' })
    await expect(service.dataset('missing')).rejects.toThrow('no published dataset "missing"')
    expect(sent.at(-1)?.[1]).toBe('Bearer renewed')
})
