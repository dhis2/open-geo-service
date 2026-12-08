import { afterEach, expect, test, vi } from 'vitest'

afterEach(() => document.head.querySelector('meta[name="geoservice-mount"]')?.remove())

test('an address on the instance takes its mount prefix, an absolute URL does not', async () => {
    document.head.insertAdjacentHTML('beforeend', '<meta name="geoservice-mount" content="/nepal">')
    vi.resetModules()
    const { instanceUrl } = await import('./config')
    expect(instanceUrl('/stac/rasters/rain/collection.json')).toBe('/nepal/stac/rasters/rain/collection.json')
    // A STAC link into a bucket.
    expect(instanceUrl('https://bucket.example.org/stac/rasters/rain/collection.json')).toBe(
        'https://bucket.example.org/stac/rasters/rain/collection.json',
    )
})
