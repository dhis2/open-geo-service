import { kindOf } from './assets.js'
import { headersFor, readCatalog, readCollection, readDataset, readLinked, type ReadOptions } from './catalog.js'
import type { DimensionState } from './rasters/dimensions.js'
import type { OpenedRaster } from './rasters/value.js'
import { rasterSource } from './rasters/source.js'
import { rasterStyle } from './rasters/style.js'
import type { CatalogEntry, Collection } from './stac.js'
import type { Row } from './tables/columns.js'
import type { FeatureCollection } from './tables/export.js'
import { tableStyle, type TableStyle } from './tables/style.js'
import { describeVariant, type Variant } from './variants.js'

/**
 * An Open Geo Service instance, or a copy of its catalog, by its address: the instance's
 * (`https://example.org/geoservice`) or a catalog's, such as a copy in a bucket. It reads only
 * the published catalog and the files the catalog names, sending `headers`, such as the
 * `Authorization: Bearer <token>` of a signed-in reader, with every request to the address's own
 * origin and never to another host the catalog names.
 */
export class GeoService {
    readonly address: string
    #headers: HeadersInit | undefined
    // Each raster's array, opened once per repository and set of headers.
    #rasters = new Map<string, Promise<OpenedRaster>>()

    constructor(address: string, { headers }: { headers?: HeadersInit } = {}) {
        // A relative address, such as an app's own `/geoservice`, is read against the page's.
        this.address = new URL(address, globalThis.location?.href).href
        this.#headers = headers
    }

    /** Replaces the headers sent to the address's origin, such as when a reader's token is renewed. */
    setHeaders(headers: HeadersInit | undefined): void {
        this.#headers = headers
        this.#rasters.clear()
    }

    /** Every published dataset: its id, title, collection address and kind. */
    datasets(): Promise<CatalogEntry[]> {
        return readCatalog(this.address, this.#options())
    }

    /** One published dataset's STAC collection, by its id; an Error when the catalog does not list it. */
    dataset(id: string): Promise<Collection> {
        return readDataset(this.address, id, this.#options())
    }

    /** The STAC collection at `href`, such as a catalog entry's, with its files' addresses made absolute. */
    collection(href: string): Promise<Collection> {
        return readCollection<Collection>(href, this.#options())
    }

    /**
     * The tables computed from a dataset, such as a raster's values per org unit: the collections
     * its `source_for` links lead to that are tables. One the reader may not open is left out.
     */
    tables(collection: Collection): Promise<Collection[]> {
        return readLinked(collection, 'source_for', 'table', this.#options())
    }

    /**
     * A dataset and its variants, the same variable at another period or with another temporal
     * statistic, each with what tells it apart, in order of title. The variants are the
     * collections of the same kind its `related` links lead to; one the reader may not open is
     * left out. A dataset without variants is the only one.
     */
    async variants(collection: Collection): Promise<Variant[]> {
        const kind = kindOf(collection)
        const others = kind ? await readLinked(collection, 'related', kind, this.#options()) : []
        return (
            [collection, ...others]
                .map(describeVariant)
                // As the Python client sorts, for any title written in the Basic Multilingual Plane
                .sort((a, b) => (a.title < b.title ? -1 : a.title > b.title ? 1 : 0))
        )
    }

    /**
     * A table's or feature collection's rows, read whole from its Parquet file: dates as ISO days,
     * a geometry as GeoJSON, and each period's name as `period`. The Parquet reader loads on the
     * first call, so an app that reads no rows never downloads it.
     */
    async rows(collection: Collection): Promise<Row[]> {
        const { readRows } = await import('./tables/rows.js')
        return readRows(collection, this.#options())
    }

    /** A feature collection's features as GeoJSON, each with its bounding box as `bbox`. */
    async features(collection: Collection): Promise<FeatureCollection> {
        const { readFeatures } = await import('./tables/rows.js')
        return readFeatures(collection, this.#options())
    }

    /**
     * How to draw a table over the features it reports on, from its rows: the choices they hold
     * as `dimensions`, and through `values(dimensions)` each feature's value and colour and a
     * legend. A class reads by its name, from the rasters the table was computed from. Null when
     * no row can be drawn.
     */
    tableStyle(collection: Collection, rows: Row[]): Promise<TableStyle | null> {
        return tableStyle(collection, rows, this.#options())
    }

    /**
     * A raster's value at `[lon, lat]`, at the steps chosen on its other axes (`dimensions`, as
     * `rasterStyle` gives them; by default the latest time); null outside the raster and for a cell
     * without a value. The first value of a raster opens its repository, at its latest version;
     * each after reads one chunk, until a step added since is asked for, which opens it again. For
     * rasters stored in longitude and latitude (EPSG:4326).
     */
    async valueAt(
        collection: Collection,
        lonLat: [number, number],
        dimensions: DimensionState[] = rasterStyle(collection).dimensions,
    ): Promise<number | null> {
        const [value = null] = await this.valuesAt(collection, [lonLat], dimensions)
        return value
    }

    /**
     * A raster's values at many points, in their order, as `valueAt` gives each: such as one
     * period's value at every facility. Each chunk holding a point is read once, so the points of
     * a country stored in one chunk per step take one read.
     */
    async valuesAt(
        collection: Collection,
        points: [number, number][],
        dimensions: DimensionState[] = rasterStyle(collection).dimensions,
    ): Promise<(number | null)[]> {
        const { stepsIn, valuesIn } = await import('./rasters/value.js')
        let raster = await this.#raster(collection)
        let steps = stepsIn(raster, dimensions)
        if (!steps) {
            // A step added since the repository was opened: open its latest snapshot.
            raster = await this.#raster(collection, true)
            steps = stepsIn(raster, dimensions)
        }
        return steps ? valuesIn(raster, points, steps) : points.map(() => null)
    }

    /** The headers to send with a request to `url`: those given when it is on the address's origin, else none. */
    headersFor(url: string): Record<string, string> {
        return headersFor(url, this.#options())
    }

    async #raster(collection: Collection, reopen = false): Promise<OpenedRaster> {
        const { openRaster } = await import('./rasters/value.js')
        const key = rasterSource(collection).repository
        let raster = this.#rasters.get(key)
        if (!raster || reopen) {
            const opened = openRaster(collection, this.#options())
            // A failed open is not kept, so the next call tries again.
            opened.catch(() => this.#rasters.get(key) === opened && this.#rasters.delete(key))
            this.#rasters.set(key, opened)
            raster = opened
        }
        return raster
    }

    #options(): ReadOptions {
        return { headers: this.#headers, origin: new URL(this.address).origin }
    }
}
