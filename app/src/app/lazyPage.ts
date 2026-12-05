import { lazy, type ComponentType } from 'react'

const RELOADED = 'geoservice-app-reloaded'

/**
 * A page loaded when it is first opened, so the app's first load carries only the frame and
 * the page asked for: `const DatasetPage = lazyPage(() => import('./DatasetPage'), 'DatasetPage')`.
 *
 * A page's file is named by its build, so after an upgrade a tab opened before it asks for
 * a file that is gone. Then the page is loaded again, once, which fetches the current build.
 */
export function lazyPage<M extends Record<string, unknown>, K extends keyof M>(load: () => Promise<M>, name: K) {
    return lazy(async () => {
        try {
            const page = (await load())[name] as ComponentType
            sessionStorage.removeItem(RELOADED)
            return { default: page }
        } catch (error) {
            if (sessionStorage.getItem(RELOADED) !== window.location.href) {
                sessionStorage.setItem(RELOADED, window.location.href)
                window.location.reload()
                return new Promise<never>(() => {})
            }
            throw error
        }
    })
}
