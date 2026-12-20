import { tilesAsset } from './assets.js'
import type { Collection } from './stac.js'

/** The tile property a feature collection's features are identified by: its key `feature_id` column. */
export function featureIdProperty(features: Collection): string | undefined {
    return (features['table:columns'] ?? []).find(
        (column) => column['ogs:represents'] === 'feature_id' && column['ogs:key'],
    )?.name
}

/** A feature collection's vector tiles: the address of its PMTiles archive, if it has one. */
export function featureTiles(features: Collection): string | undefined {
    return tilesAsset(features)?.href
}
