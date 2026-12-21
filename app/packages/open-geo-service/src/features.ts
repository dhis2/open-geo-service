import { tilesAsset } from './assets.js'
import type { Collection } from './stac.js'

/** The tile property a feature collection's features are identified by: its one-column `table:primary_key`. */
export function featureIdProperty(features: Collection): string | undefined {
    const key = features['table:primary_key'] ?? []
    return key.length === 1 ? key[0] : undefined
}

/** A feature collection's vector tiles: the address of its PMTiles archive, if it has one. */
export function featureTiles(features: Collection): string | undefined {
    return tilesAsset(features)?.href
}
