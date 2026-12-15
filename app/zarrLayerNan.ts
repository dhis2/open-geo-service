import type { Plugin } from 'vite'

// On Direct3D, the browser's default on Windows, the shader compiler removes isnan(), so
// zarr-layer drew no-data in the colormap's lowest colour (CLIM-2194). A test on the value's
// bits is kept. Remove this once carbonplan/zarr-layer#110 is fixed (CLIM-2259).
const ZARR_LAYER = '@carbonplan/zarr-layer/dist/index.js'
const ISNAN_CALLS = 5
const ISNAN = /isnan\(([^()]*)\)/g

/** zarr-layer's bundle with each `isnan(x)` in its shaders replaced by a bit test for NaN. */
export function replaceIsnan(code: string): string {
    const found = code.match(ISNAN)?.length ?? 0
    if (found !== ISNAN_CALLS) {
        throw new Error(
            `zarr-layer has ${found} isnan() calls where ${ISNAN_CALLS} were expected: if ` +
                'carbonplan/zarr-layer#110 is fixed, remove zarrLayerNan.ts; otherwise update it.',
        )
    }
    return code.replace(ISNAN, '((floatBitsToUint($1) & 0x7fffffffu) > 0x7f800000u)')
}

/** Applies `replaceIsnan` to zarr-layer in the build and on the dev server. */
export function zarrLayerNan(): Plugin {
    return {
        name: 'zarr-layer-nan',
        transform(code, id) {
            return id.replaceAll('\\', '/').includes(ZARR_LAYER) ? replaceIsnan(code) : null
        },
    }
}

// The dev server pre-bundles dependencies without running plugins, so zarr-layer is kept out.
export const zarrLayerNanOptimizeDeps = { exclude: ['@carbonplan/zarr-layer'] }
