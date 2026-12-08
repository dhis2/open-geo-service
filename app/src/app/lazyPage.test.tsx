import { render, screen } from '@testing-library/react'
import { Suspense } from 'react'
import { afterEach, expect, test, vi } from 'vitest'
import { lazyPage } from './lazyPage'
import { PageBoundary } from './PageBoundary'

afterEach(() => {
    sessionStorage.clear()
    vi.restoreAllMocks()
})

const gone = () => Promise.reject(new TypeError('Failed to fetch dynamically imported module'))

function show(Page: ReturnType<typeof lazyPage>) {
    render(
        <PageBoundary>
            <Suspense fallback="loading">
                <Page />
            </Suspense>
        </PageBoundary>,
    )
}

test('a page whose file is gone since the tab opened loads the current build, once', async () => {
    const reload = vi.fn()
    vi.spyOn(window, 'location', 'get').mockReturnValue({ ...window.location, href: 'http://x/app/', reload })
    vi.spyOn(console, 'error').mockImplementation(() => {})

    show(lazyPage(gone, 'Page'))
    await vi.waitFor(() => expect(reload).toHaveBeenCalledTimes(1))

    // Still gone after that reload: the frame stays and says so, rather than a blank window.
    show(lazyPage(gone, 'Page'))
    expect(await screen.findByText('This page could not be shown')).toBeTruthy()
    expect(reload).toHaveBeenCalledTimes(1)
})
