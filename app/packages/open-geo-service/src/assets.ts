import type { Collection, Kind, StacAsset } from './stac.js'

// A collection's files, found as any Portolan or STAC catalog describes them: by their media type
// and role, never by the key a writer gave the asset.

const PARQUET = /parquet/i
const ICECHUNK = 'application/vnd.zarr+icechunk'
const PMTILES = 'application/vnd.pmtiles'

function find(collection: Collection, test: (asset: StacAsset) => boolean): StacAsset | undefined {
    return Object.values(collection.assets ?? {}).find(test)
}

const hasRole = (asset: StacAsset, role: string) => asset.roles?.includes(role) ?? false

/** A table's or feature collection's Parquet file: its data asset in Parquet. */
export function parquetAsset(collection: Collection): StacAsset | undefined {
    return (
        find(collection, (asset) => hasRole(asset, 'data') && PARQUET.test(asset.type ?? '')) ??
        find(collection, (asset) => PARQUET.test(asset.type ?? '') || asset.href.endsWith('.parquet'))
    )
}

/** A raster's Icechunk repository. */
export function icechunkAsset(collection: Collection): StacAsset | undefined {
    return find(collection, (asset) => asset.type === ICECHUNK || /\.icechunk\/?$/.test(asset.href))
}

/** A feature collection's vector tiles, a PMTiles archive. */
export function tilesAsset(collection: Collection): StacAsset | undefined {
    return find(collection, (asset) => asset.type === PMTILES || asset.href.endsWith('.pmtiles'))
}

/** A feature collection's map style. */
export function styleAsset(collection: Collection): StacAsset | undefined {
    return find(collection, (asset) => hasRole(asset, 'style'))
}

/**
 * What a collection holds, from its files: a raster when it has an Icechunk repository; a table
 * when it has a Parquet file and lists its columns but no geometry (STAC's
 * `table:primary_geometry`), though it describes its key columns as a data cube's dimensions; a
 * raster for any other data cube, such as Zarr with its items listed in Parquet; otherwise, with a
 * Parquet file, features, as Portolan counts any GeoParquet. Undefined for anything else.
 */
export function kindOf(collection: Collection): Kind | undefined {
    if (icechunkAsset(collection)) {
        return 'raster'
    }
    const parquet = parquetAsset(collection)
    if (parquet && collection['table:columns'] && !collection['table:primary_geometry']) {
        return 'table'
    }
    if (collection['cube:dimensions']) {
        return 'raster'
    }
    return parquet ? 'vector' : undefined
}
