import { cleanup } from '@testing-library/react'
import { afterEach, vi } from 'vitest'

afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
})

// jsdom lays nothing out, so it has no scrollIntoView; HighTable scrolls to the cell in focus.
// A test run in plain Node has no Element at all.
if (typeof Element !== 'undefined') {
    Element.prototype.scrollIntoView ??= () => {}
}
