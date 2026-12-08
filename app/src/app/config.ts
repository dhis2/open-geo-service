/**
 * Where the app runs, as the server tells it (system/app.py), so one build works under any
 * deployment prefix:
 *
 * - `mount`: the instance's address prefix, '' or '/nepal'. API calls and links to the
 *   instance's own pages (sign-in, the map viewer, the openEO editor) start with it.
 * - `basename`: where the app's own pages start, the router's base: `{mount}/app`.
 *
 * Served by Vite in development there are no tags: the app is at /app/ and the API on the same
 * origin, through Vite's proxy.
 */
function meta(name: string): string | null {
    return document.querySelector<HTMLMetaElement>(`meta[name="${name}"]`)?.content ?? null
}

export const mount = meta('geoservice-mount') ?? ''
export const basename = meta('geoservice-app-base') ?? '/app'

/**
 * An address on the instance, outside the app: `instanceUrl('/sign-in')`. An absolute URL, such
 * as a STAC link into a bucket, is returned as it is.
 */
export function instanceUrl(path: string): string {
    return /^[a-z][a-z0-9+.-]*:/i.test(path) ? path : `${mount}${path}`
}
