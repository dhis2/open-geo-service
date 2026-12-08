import { NotFoundError } from 'icechunk-js'
import { afterEach, expect, test, vi } from 'vitest'
import { bucketStorage } from './bucket'
import type { Collection } from './catalog'

const CREDENTIALS = 'https://geo.example.org/datasets/rain/credentials'
const FOLDER = 'https://bucket.s3.eu-west-1.amazonaws.com/geo/catalog/rasters/rain/'
const icechunk = {
    href: 'https://geo.example.org/icechunk/rain/',
    alternate: { s3: { href: 's3://bucket/geo/catalog/rasters/rain/rain.icechunk/' } },
}
const collection: Collection = {
    assets: { icechunk },
    links: [{ rel: 'credentials', href: CREDENTIALS, type: 'application/json' }],
}

function issued(minutes: number, key = 'KEY1') {
    return {
        type: 's3',
        bucket: 'bucket',
        prefix: 'geo/catalog/rasters/rain/',
        region: 'eu-west-1',
        url: FOLDER,
        access_key_id: key,
        secret_access_key: 'secret',
        session_token: 'session',
        expiration: new Date(Date.now() + minutes * 60_000).toISOString(),
    }
}

// Answers the credentials, then each read of the bucket from `objects`, recording every request.
function serve(credentials: ReturnType<typeof issued>[], objects: Record<string, Response>) {
    const requests: Request[] = []
    vi.stubGlobal(
        'fetch',
        vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
            const request = new Request(input, init)
            requests.push(request)
            if (request.url === CREDENTIALS) {
                return Response.json(credentials.shift())
            }
            return objects[request.url]?.clone() ?? new Response(null, { status: 404 })
        }),
    )
    return requests
}

afterEach(() => {
    vi.unstubAllGlobals()
})

test('a dataset offered in the bucket is read from there, each read signed with the credentials', async () => {
    const requests = serve([issued(15)], {
        [`${FOLDER}rain.icechunk/repo`]: new Response(new Uint8Array([2, 3]), { status: 206 }),
    })
    const storage = bucketStorage(collection, icechunk)

    expect(await storage!.getObject('repo', { start: 1, end: 3 })).toEqual(new Uint8Array([2, 3]))
    const read = requests.at(-1)!
    expect(read.url).toBe(`${FOLDER}rain.icechunk/repo`)
    expect(read.headers.get('range')).toBe('bytes=1-2')
    expect(read.headers.get('authorization')).toMatch(/^AWS4-HMAC-SHA256 Credential=KEY1\/\d+\/eu-west-1\/s3\//)
    expect(read.headers.get('x-amz-security-token')).toBe('session')
    await expect(storage!.getObject('snapshots/missing')).rejects.toBeInstanceOf(NotFoundError)
    // Fetched once while they last.
    expect(requests.filter((request) => request.url === CREDENTIALS)).toHaveLength(1)
})

test('credentials about to expire are replaced before the next read', async () => {
    const requests = serve([issued(0.5), issued(15, 'KEY2')], {
        [`${FOLDER}rain.icechunk/repo`]: new Response(new Uint8Array([1])),
    })
    const storage = bucketStorage(collection, icechunk)!

    await storage.getObject('repo')
    await storage.getObject('repo')

    expect(requests.filter((request) => request.url === CREDENTIALS)).toHaveLength(2)
    expect(requests.at(-1)!.headers.get('authorization')).toContain('Credential=KEY2/')
})

test('a dataset without credentials offered is read through GeoService', () => {
    expect(bucketStorage({ assets: { icechunk } }, icechunk)).toBeNull()
    expect(bucketStorage(collection, { href: icechunk.href })).toBeNull()
})
