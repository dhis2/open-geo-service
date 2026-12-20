import { readFileSync } from 'node:fs'
import { expect, onTestFinished, test, vi } from 'vitest'
import { readCatalog } from './catalog'
import { readRows } from './tables/rows'

const ROOT = 'https://geoservice.example/stac/catalog.json'

test('sends the headers given with every request, to read a restricted dataset', async () => {
    const parquet = readFileSync('src/test/districts.parquet')
    const documents: Record<string, unknown> = {
        [ROOT]: { links: [{ rel: 'child', href: './vectors/catalog.json' }] },
        'https://geoservice.example/stac/vectors/catalog.json': {
            id: 'vectors',
            links: [{ rel: 'child', href: './districts/collection.json', title: 'Districts' }],
        },
    }
    const sent: [string, string | null][] = []
    const fetch = vi.fn(async (url: string, init?: RequestInit) => {
        sent.push([url, new Headers(init?.headers).get('Authorization')])
        return url.endsWith('.parquet') ? new Response(parquet) : Response.json(documents[url])
    })
    vi.stubGlobal('fetch', fetch)
    onTestFinished(() => void vi.unstubAllGlobals())
    const headers = { Authorization: 'Bearer reader-token' }

    const [entry] = await readCatalog(ROOT, { headers })
    expect(entry).toMatchObject({ id: 'districts', title: 'Districts', kind: 'vector' })
    const rows = await readRows(
        { assets: { data: { href: 'https://geoservice.example/stac/vectors/districts/districts.parquet' } } },
        { headers },
    )
    expect(rows.length).toBeGreaterThan(0)
    expect(sent.map(([, authorization]) => authorization)).toEqual(Array(3).fill('Bearer reader-token'))
})
