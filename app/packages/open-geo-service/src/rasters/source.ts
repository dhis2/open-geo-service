import { icechunkAsset } from '../assets.js'
import type { Collection } from '../stac.js'
import type { DimensionState } from './dimensions.js'

/**
 * Where a raster's data is: its Icechunk repository, and the branch to read, `main`, the version
 * the instance serves (`ingest` can hold a sync in progress). An Icechunk reader opens it, such
 * as icechunk-js, whose store zarrita reads. Throws when the collection has no Icechunk repository.
 */
export function rasterSource(collection: Collection): { repository: string; branch: string } {
    const repository = icechunkAsset(collection)?.href
    if (!repository) {
        throw new Error('No Icechunk asset found in this collection.')
    }
    return { repository, branch: 'main' }
}

/**
 * The step chosen on each non-spatial axis, by index, which reduces the cube to the 2-D slice to
 * draw. By index, not value: a CF time axis holds raw offsets that never match a step's label.
 */
export function stepIndices(states: DimensionState[]): Record<string, number> {
    return Object.fromEntries(states.map((state) => [state.key, state.index]))
}
