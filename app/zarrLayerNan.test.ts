// @vitest-environment node
import { readFileSync } from 'node:fs'
import { replaceIsnan } from './zarrLayerNan'

test('the installed zarr-layer has every isnan() replaced', () => {
    const library = new URL('./node_modules/@carbonplan/zarr-layer/dist/index.js', import.meta.url)
    const code = replaceIsnan(readFileSync(library, 'utf8'))
    expect(code).not.toContain('isnan(')
    expect(code.match(/floatBitsToUint/g)).toHaveLength(5)
})
