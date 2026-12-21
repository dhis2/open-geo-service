import { ZarrLayer } from '@carbonplan/zarr-layer'
import { IcechunkStore } from 'icechunk-js'
import { addProtocol, Map as MapLibreMap, Popup, setWorkerUrl, type MapLayerMouseEvent } from 'maplibre-gl'
// MapLibre finds its worker beside its own file, which a bundle moves; this is the worker built
// for the app, with the code it shares with MapLibre inlined.
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url'
import { Protocol as PMTilesProtocol } from 'pmtiles'
import { ApiError } from '../../api/client'
import { instanceUrl } from '../../app/config'
import { geoService } from '../../api/stac'
import { fetchCollection, fetchInstanceCollection, isInstanceFile } from './catalog'
import { featureLabel, licenceOf, sourceOf } from './describe'
import { formatLegendValue } from './legend'
import {
    featureIdProperty,
    parquetAsset,
    rasterSource,
    rasterStyle,
    ReadError,
    styleAsset,
    type CatalogEntry,
    type Collection,
    type DimensionState,
    type Kind,
    type LegendStyle,
    type Row,
} from 'open-geo-service'
import {
    colorExpression,
    readFeatureStyle,
    selectorOf,
    zarrLayerOptions,
    type FeatureStyle,
} from 'open-geo-service/maplibre'

setWorkerUrl(workerUrl)
// A feature collection is drawn from its PMTiles archive (CLIM-1177): MapLibre reads the tiles
// in view with range requests, through the `pmtiles://` protocol.
addProtocol('pmtiles', new PMTilesProtocol().tile)

export const MAP_UNAVAILABLE =
    'Map rendering is unavailable in this browser session because WebGL could not be initialized. Dataset discovery still works.'

const RASTER_LAYER = 'zarr-layer'
// The style a feature collection publishes (features/tiles.py) uses these fixed ids, so taking
// one down is one place and a second collection never collides with the first.
const FEATURE_SOURCE = 'features'
const FEATURE_LAYERS = ['features-fill', 'features-line', 'features-point']

// What a click on a feature adds to its name: a table's value for it, while a table is shown.
const featureValues = new WeakMap<MapLibreMap, (properties: Record<string, unknown>) => string>()

/**
 * The map, opened on the instance's extent when there is one. Built after the extent is known,
 * so it opens on the instance's own area rather than on the world and then moving.
 * `onUnavailable` is told when WebGL cannot draw, `onNoBasemap` when the base map cannot load.
 */
export function createMap(
    container: HTMLElement,
    bbox: number[] | undefined,
    onUnavailable: () => void,
    onNoBasemap: () => void,
): MapLibreMap | null {
    const [xmin, ymin, xmax, ymax] = bbox ?? []
    const bounds =
        xmin !== undefined && ymin !== undefined && xmax !== undefined && ymax !== undefined
            ? ([
                  [xmin, ymin],
                  [xmax, ymax],
              ] as [[number, number], [number, number]])
            : undefined
    let map: MapLibreMap
    try {
        map = new MapLibreMap({
            container,
            style: 'https://tiles.openfreemap.org/styles/positron',
            ...(bounds ? { bounds } : { center: [20, 20], zoom: 1.5 }),
            fitBoundsOptions: { padding: 40, maxZoom: 10, animate: false, duration: 0 },
            attributionControl: { compact: true },
        })
    } catch {
        onUnavailable()
        return null
    }
    // Not `isStyleLoaded()`, which is false again while tiles load, long after `load`.
    let loaded = false
    map.on('load', () => {
        loaded = true
        map.setProjection({ type: 'globe' })
    })
    // The base map comes from openfreemap.org. Offline, or where that is blocked, its style never
    // loads and neither does the map, so the map falls back to an empty style: the datasets, all
    // read from the instance, are still drawn. Only before `load`, when no dataset is drawn yet.
    let blank = false
    map.on('error', (event: { error?: { message?: string } }) => {
        if ((event.error?.message ?? '').toLowerCase().includes('webgl')) {
            onUnavailable()
        } else if (!blank && !loaded) {
            blank = true
            map.setStyle({ version: 8, sources: {}, layers: [] })
            onNoBasemap()
        }
    })
    // Registered once for the fixed feature layer ids; they apply to whichever collection is
    // shown, and do nothing while none is. A click names the feature under it.
    let popup: Popup | null = null
    for (const id of FEATURE_LAYERS) {
        map.on('click', id, (event: MapLayerMouseEvent) => {
            const properties = event.features?.[0]?.properties ?? {}
            const name = featureLabel(properties)
            const value = featureValues.get(map)?.(properties)
            const label = value === undefined ? name : name ? `${name}: ${value}` : value
            popup?.remove()
            if (label) {
                popup = new Popup({ className: 'feature-popup', closeButton: false, offset: 6 })
                    .setLngLat(event.lngLat)
                    .setText(label)
                    .addTo(map)
            }
        })
        map.on('mouseenter', id, () => (map.getCanvas().style.cursor = 'pointer'))
        map.on('mouseleave', id, () => (map.getCanvas().style.cursor = ''))
    }
    // Without a close button, a click elsewhere on the map (MapLibre's default) or Escape closes it.
    container.addEventListener('keydown', (event) => {
        if (event.key === 'Escape') {
            popup?.remove()
        }
    })
    return map
}

/** What the panel shows about the dataset on the map. */
export type Shown = {
    kind: Kind
    source: string
    /** Null for a feature collection, whose values have no units. */
    units: string | null
    description: string
    licence: { label: string; href?: string }
    legend?: LegendStyle
    dimensions: DimensionState[]
    status: string
    /**
     * Moves the dataset to the steps chosen: a raster's selector, or a table's colours. A table
     * gives back what its new values change in the panel.
     */
    select?: (states: DimensionState[]) => void | Pick<Shown, 'units' | 'legend' | 'status'>
}

/** Whether a read was refused: the catalogs list a restricted dataset to everyone, but only its readers may open it. */
function restricted(error: unknown): boolean {
    return (error instanceof ApiError || error instanceof ReadError) && (error.status === 401 || error.status === 403)
}

/** Takes down whatever dataset the map shows: its raster or its features and their popup. */
export function clearDataset(map: MapLibreMap): void {
    if (map.getLayer(RASTER_LAYER)) {
        map.removeLayer(RASTER_LAYER)
    }
    clearFeatures(map)
    featureValues.delete(map)
}

function clearFeatures(map: MapLibreMap): void {
    for (const id of FEATURE_LAYERS) {
        if (map.getLayer(id)) {
            map.removeLayer(id)
        }
    }
    if (map.getSource(FEATURE_SOURCE)) {
        map.removeSource(FEATURE_SOURCE)
    }
    closePopups()
}

function closePopups(): void {
    for (const popup of document.querySelectorAll('.feature-popup')) {
        popup.remove()
    }
}

/**
 * Draws one dataset and says what the panel shows about it. `superseded` says whether another
 * dataset has been chosen since: every step after a wait checks it, so a slow load never adds
 * its layer after a newer one. Throws with a message for the reader when it cannot draw.
 */
export async function showDataset(
    map: MapLibreMap,
    entry: CatalogEntry,
    catalog: CatalogEntry[],
    superseded: () => boolean,
): Promise<Shown | null> {
    let collection: Collection
    try {
        collection = await fetchCollection(entry.id, entry.href)
    } catch (error) {
        if (restricted(error)) {
            throw new Error('This dataset is restricted. Sign in as one of its readers to see it on the map.', {
                cause: error,
            })
        }
        throw new Error(`Failed to load collection: ${(error as Error).message}`, { cause: error })
    }
    if (superseded()) {
        return null
    }
    if (entry.kind === 'table') {
        return showTable(map, collection, entry, catalog, superseded)
    }
    return entry.kind === 'vector'
        ? showFeatures(map, collection, entry, superseded)
        : showRaster(map, collection, entry.id, superseded)
}

async function showRaster(
    map: MapLibreMap,
    collection: Collection,
    datasetId: string,
    superseded: () => boolean,
): Promise<Shown | null> {
    const { repository, branch } = rasterSource(collection)
    const style = rasterStyle(collection)
    const { dimensions } = style
    // A raster is read from its Icechunk repository (CLIM-1580): the browser resolves chunks from
    // the manifests itself, so a bucket or CDN can serve the files too.
    let store: IcechunkStore
    try {
        store = await IcechunkStore.open(repository, { branch })
    } catch (error) {
        throw new Error(`Failed to open the dataset's repository: ${(error as Error).message}`, { cause: error })
    }
    if (superseded()) {
        return null
    }
    let layer: ZarrLayer
    try {
        layer = new ZarrLayer({ id: RASTER_LAYER, store, opacity: 1, ...zarrLayerOptions(collection, dimensions) })
        map.addLayer(layer)
        // Boundaries and labels stay above the data.
        for (const item of map.getStyle().layers) {
            if ((item.type === 'line' && item.id.startsWith('boundary')) || item.type === 'symbol') {
                map.moveLayer(item.id)
            }
        }
    } catch (error) {
        throw new Error(`Failed to create layer: ${(error as Error).message}`, { cause: error })
    }
    const source = collection.keywords?.find(
        (k) => k !== 'zarr' && k !== 'stac' && k !== style.variable && k !== datasetId,
    )
    // A generated description tells a reader nothing the dataset's name does not.
    const description = collection.description ?? ''
    const generated = description === `Published GeoZarr dataset for ${collection.title}`
    return {
        kind: 'raster',
        source: source ?? '—',
        units: style.units,
        description: generated ? '' : description,
        licence: licenceOf(collection),
        legend: style,
        dimensions,
        status: '',
        select: (states) => {
            layer.setSelector(selectorOf(states)).catch((error: unknown) => console.error(error))
        },
    }
}

async function showFeatures(
    map: MapLibreMap,
    collection: Collection,
    entry: CatalogEntry,
    superseded: () => boolean,
): Promise<Shown | null> {
    if (!(await addFeatures(map, collection, entry, superseded))) {
        return null
    }
    const count = collection['table:row_count']
    const counted = count == null ? '' : `${count} feature${count === 1 ? '' : 's'}. `
    return {
        kind: 'vector',
        source: sourceOf(collection),
        units: null,
        description: collection.description ?? '',
        licence: licenceOf(collection),
        dimensions: [],
        status: `${counted}Click one to see its name.`,
    }
}

/** Adds a feature collection's layers with its style; false when another dataset was chosen meanwhile. */
async function addFeatures(
    map: MapLibreMap,
    collection: Collection,
    entry: CatalogEntry,
    superseded: () => boolean,
): Promise<boolean> {
    const style = await featureStyle(collection, entry)
    if (superseded()) {
        return false
    }
    addStyle(map, style)
    return true
}

/**
 * A feature collection's style; throws when it cannot be drawn. Read from GeoService when the
 * bucket's copy refuses: a new public grant reaches the bucket's files one by one (instance
 * guide), so its collection can answer while its style still refuses.
 */
async function featureStyle(collection: Collection, entry: CatalogEntry): Promise<FeatureStyle> {
    try {
        return await styleOf(collection, entry.id)
    } catch (error) {
        const styleHref = styleAsset(collection)?.href
        if (!styleHref || isInstanceFile(styleHref, entry.href)) {
            throw error
        }
        return styleOf(await fetchInstanceCollection(entry.href), entry.id)
    }
}

// A catalog written without GEOSERVICE_BASE_URL has no style, which could name its tiles only
// relatively; this instance serves it, with the attribution an open licence such as ODbL
// requires, so a collection is never drawn without it.
function styleOf(collection: Collection, datasetId: string): Promise<FeatureStyle> {
    return readFeatureStyle(geoService(), collection, {
        styleHref: instanceUrl(`/features/${encodeURIComponent(datasetId)}/styles/default.json`),
    })
}

function addStyle(map: MapLibreMap, { sources, layers }: FeatureStyle): void {
    try {
        for (const [id, source] of Object.entries(sources)) {
            map.addSource(id, source as Parameters<MapLibreMap['addSource']>[1])
        }
        for (const layer of layers) {
            map.addLayer(layer as Parameters<MapLibreMap['addLayer']>[0])
        }
        for (const item of map.getStyle().layers) {
            if (item.type === 'symbol') {
                map.moveLayer(item.id)
            }
        }
    } catch (error) {
        throw new Error(`Failed to create layer: ${(error as Error).message}`, { cause: error })
    }
}

// A feature without a value in the period and choices selected is left unfilled.
const NO_VALUE_COLOUR = 'rgba(0, 0, 0, 0)'

/**
 * A table's rows, read from its Parquet file; from GeoService when the bucket's copy refuses, as
 * a feature collection's style is (`featureStyle`).
 */
async function tableRows(collection: Collection, entry: CatalogEntry): Promise<Row[]> {
    try {
        return await geoService().rows(collection)
    } catch (error) {
        const href = parquetAsset(collection)?.href
        if (!href || isInstanceFile(href, entry.href)) {
            throw error
        }
        return geoService().rows(await fetchInstanceCollection(entry.href))
    }
}

/**
 * A table dataset over the feature collection its rows report on (CLIM-2126): each feature
 * coloured by its value for one period, with a slider over the periods (none for a table with no
 * period, whose values are drawn as one period, CLIM-2302) and a dropdown for each
 * other choice its rows hold (the value column, a class). Every row is read once, and the
 * features drawn once; the controls only recolour them.
 */
async function showTable(
    map: MapLibreMap,
    collection: Collection,
    entry: CatalogEntry,
    catalog: CatalogEntry[],
    superseded: () => boolean,
): Promise<Shown | null> {
    let all: Row[]
    try {
        all = await tableRows(collection, entry)
    } catch (error) {
        throw new Error(`Failed to load the table's rows: ${(error as Error).message}`, { cause: error })
    }
    const style = await geoService().tableStyle(collection, all)
    if (superseded()) {
        return null
    }
    const base = {
        kind: 'table' as const,
        source: sourceOf(collection),
        description: collection.description ?? '',
        licence: licenceOf(collection),
    }
    if (!style) {
        return { ...base, units: '', dimensions: [], status: 'This table has no rows to draw yet.' }
    }
    const { dimensions } = style
    const paint = (states: DimensionState[], idProperty: string): Pick<Shown, 'units' | 'legend'> => {
        const { byFeature, units, colour, legend } = style.values(states)
        // An open popup names a value of the selection before.
        closePopups()
        if (map.getLayer('features-fill')) {
            map.setPaintProperty(
                'features-fill',
                'fill-color',
                colorExpression(idProperty, byFeature, colour, NO_VALUE_COLOUR),
            )
            map.setPaintProperty('features-fill', 'fill-opacity', 0.8)
        }
        if (map.getLayer('features-point')) {
            map.setPaintProperty(
                'features-point',
                'circle-color',
                colorExpression(idProperty, byFeature, colour, '#999'),
            )
            // Drawn as in the table's thumbnail (`render_features_png`): 16 pixels across, with a
            // dark outline that keeps a value coloured near white visible.
            map.setPaintProperty('features-point', 'circle-radius', 8)
            map.setPaintProperty('features-point', 'circle-stroke-color', '#2f5f2f')
            map.setPaintProperty('features-point', 'circle-stroke-width', 1)
        }
        featureValues.set(map, (properties) => {
            const value = byFeature.get(String(properties[idProperty]))
            return value === undefined ? 'no value' : `${formatLegendValue(value)}${units ? ` ${units}` : ''}`
        })
        return { units, legend }
    }

    const idProperty = await showTableFeatures(map, catalog, style.collection, superseded)
    if (!idProperty) {
        return null
    }
    const prompt = 'Click a feature to see its value.'
    const select = (states: DimensionState[]) => ({ ...paint(states, idProperty), status: prompt })
    return { ...base, ...select(dimensions), dimensions, select }
}

/**
 * Draws the feature collection a table reports on, with its own style (and the attribution its
 * licence requires), and gives the tile property its features are identified by; null when
 * another dataset was chosen meanwhile.
 */
async function showTableFeatures(
    map: MapLibreMap,
    catalog: CatalogEntry[],
    collectionId: string,
    superseded: () => boolean,
): Promise<string | null> {
    const entry = catalog.find((item) => item.kind === 'vector' && item.id === collectionId)
    if (!entry) {
        throw new Error(`The feature collection "${collectionId}" this table reports on is not published.`)
    }
    let features: Collection
    try {
        features = await fetchCollection(collectionId, entry.href)
    } catch (error) {
        if (restricted(error)) {
            throw new Error(
                `The feature collection "${collectionId}" is restricted. Sign in as one of its readers to see this table on the map.`,
                { cause: error },
            )
        }
        throw new Error(`Failed to load the feature collection: ${(error as Error).message}`, { cause: error })
    }
    const idProperty = featureIdProperty(features)
    if (!idProperty) {
        throw new Error(`The feature collection "${collectionId}" does not say which property identifies a feature.`)
    }
    // Read before the collection drawn now is taken down, so a failure never leaves it half replaced.
    const style = await featureStyle(features, entry)
    if (superseded()) {
        return null
    }
    clearFeatures(map)
    addStyle(map, style)
    return idProperty
}
