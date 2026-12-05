import { lazy, type ComponentType } from 'react'

/**
 * A page loaded when it is first opened, so the app's first load carries only the frame and
 * the page asked for: `const DatasetPage = lazyPage(() => import('./DatasetPage'), 'DatasetPage')`.
 */
export function lazyPage<M extends Record<string, unknown>, K extends keyof M>(load: () => Promise<M>, name: K) {
    return lazy(async () => ({ default: (await load())[name] as ComponentType }))
}
