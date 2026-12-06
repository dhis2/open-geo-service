import createClient from 'openapi-fetch'
import { mount } from '../app/config'
import type { components, paths } from './schema'

/** The API, typed from its OpenAPI document (app/openapi.json, `make app-api-types`). */
export const api = createClient<paths>({
    // Absolute, as the Request it builds needs outside a browser (the tests).
    baseUrl: `${window.location.origin}${mount}`,
    headers: { Accept: 'application/json' },
    // Looked up on each call rather than kept from now, so the tests can stub it.
    fetch: (request) => globalThis.fetch(request),
})

export type Schemas = components['schemas']

/** A refused or failed request, with the server's explanation as its message. */
export class ApiError extends Error {
    readonly status: number

    constructor(status: number, body: unknown) {
        super(describe(status, body))
        this.status = status
    }
}

/**
 * The data of an openapi-fetch result, or an ApiError. TanStack Query's functions use it, so a
 * refused request reaches the page as an error.
 *
 * The routes that also serve a page document an HTML string beside their JSON; the app always
 * asks for JSON, so the string is left out of the type.
 */
export async function unwrap<T>(
    request: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<Exclude<NonNullable<T>, string>> {
    const { data, error, response } = await request
    if (!response.ok || error !== undefined) {
        throw new ApiError(response.status, error)
    }
    return data as Exclude<NonNullable<T>, string>
}

// The server answers `{"detail": ...}` (a message, an object, or one entry per validation
// problem), and its openEO routes `{"message": ...}`.
function describe(status: number, body: unknown): string {
    if (body && typeof body === 'object') {
        const { message, detail } = body as { message?: unknown; detail?: unknown }
        if (typeof message === 'string') {
            return message
        }
        if (typeof detail === 'string') {
            return detail
        }
        if (Array.isArray(detail)) {
            return detail.map(validationMessage).join('; ')
        }
        if (detail && typeof detail === 'object') {
            const inner = detail as { message?: unknown; errors?: unknown }
            if (typeof inner.message === 'string') {
                return inner.message
            }
            return JSON.stringify(detail)
        }
    }
    return `The server answered ${status}`
}

function validationMessage(entry: unknown): string {
    const { loc, msg } = (entry ?? {}) as { loc?: unknown[]; msg?: string }
    const where = (loc ?? []).filter((part) => part !== 'body').join('.')
    // Pydantic's prefix for a rule a model raises, which tells a reader nothing.
    const text = msg?.replace(/^Value error, /, '')
    return where ? `${where}: ${text}` : (text ?? 'invalid')
}
