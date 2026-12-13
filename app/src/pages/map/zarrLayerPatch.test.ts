// @vitest-environment node
import { readFileSync } from 'node:fs'

// patches/@carbonplan+zarr-layer+*.patch: on Direct3D, isnan() is compiled away and no-data is
// coloured (CLIM-2194). Fails if the installed library is unpatched, such as after an upgrade.
test('the installed zarr-layer hides no-data without isnan()', () => {
    const library = new URL('../../../node_modules/@carbonplan/zarr-layer/dist/index.js', import.meta.url)
    expect(readFileSync(library, 'utf8')).not.toContain('isnan(')
})
