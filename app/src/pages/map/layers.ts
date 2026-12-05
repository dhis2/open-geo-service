import { ZarrLayer } from '@carbonplan/zarr-layer'
import { IcechunkStore } from 'icechunk-js'
import { addProtocol, Map as MapLibreMap, Popup, setWorkerUrl, type MapLayerMouseEvent } from 'maplibre-gl'
// MapLibre finds its worker beside its own file, which a bundle moves; this is the worker built
// for the app, with the code it shares with MapLibre inlined.
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url'
import { Protocol as PMTilesProtocol } from 'pmtiles'
import { ApiError } from '../../api/client'
import { instanceUrl } from '../../app/config'
import { type CatalogEntry, type Collection, fetchCollection, fetchInstanceCollection } from './catalog'
import { rasterStyle, type RasterStyle } from './colours'
import { dimensionStates, selectorOf, type DimensionState } from './dimensions'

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
            const label = featureLabel(event.features?.[0]?.properties ?? {})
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

function featureLabel(properties: Record<string, unknown>): string {
    if (properties.name) {
        return String(properties.name)
    }
    const text = Object.values(properties).find((value) => typeof value === 'string' && value)
    return typeof text === 'string' ? text : ''
}

/** What the panel shows about the dataset on the map. */
export type Shown = {
    kind: 'raster' | 'vector'
    source: string
    /** Null for a feature collection, whose values have no units. */
    units: string | null
    description: string
    licence: { label: string; href?: string }
    raster?: RasterStyle
    dimensions: DimensionState[]
    status: string
    /** Moves the raster to the steps chosen; nothing for a feature collection. */
    select?: (states: DimensionState[]) => void
}

/** Takes down whatever dataset the map shows: its raster or its features and their popup. */
export function clearDataset(map: MapLibreMap): void {
    if (map.getLayer(RASTER_LAYER)) {
        map.removeLayer(RASTER_LAYER)
    }
    for (const id of FEATURE_LAYERS) {
        if (map.getLayer(id)) {
            map.removeLayer(id)
        }
    }
    if (map.getSource(FEATURE_SOURCE)) {
        map.removeSource(FEATURE_SOURCE)
    }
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
    superseded: () => boolean,
): Promise<Shown | null> {
    let collection: Collection
    try {
        collection = await fetchCollection(entry.id, entry.href)
    } catch (error) {
        // The catalogs list a restricted dataset to everyone; only its readers may open it.
        if (error instanceof ApiError && (error.status === 401 || error.status === 403)) {
            throw new Error('This dataset is restricted. Sign in as one of its readers to see it on the map.', {
                cause: error,
            })
        }
        throw new Error(`Failed to load collection: ${(error as Error).message}`, { cause: error })
    }
    if (superseded()) {
        return null
    }
    return collection.assets?.data?.type === 'application/vnd.apache.parquet'
        ? showFeatures(map, collection, entry, superseded)
        : showRaster(map, collection, entry.id, superseded)
}

async function showRaster(
    map: MapLibreMap,
    collection: Collection,
    datasetId: string,
    superseded: () => boolean,
): Promise<Shown | null> {
    const icechunk = collection.assets?.icechunk
    if (!icechunk?.href) {
        throw new Error('No Icechunk asset found in this collection.')
    }
    const style = rasterStyle(collection)
    const dimensions = dimensionStates(collection['cube:dimensions'])
    // A raster is read from its Icechunk repository, not chunk by chunk through `/zarr`
    // (CLIM-1580): the browser resolves chunks from the manifests itself, so a bucket or CDN can
    // serve the files too. `main` is what GeoService serves; `ingest` can hold a sync in progress.
    let store: IcechunkStore
    try {
        store = await IcechunkStore.open(icechunk.href, { branch: 'main' })
    } catch (error) {
        throw new Error(`Failed to open the dataset's repository: ${(error as Error).message}`, { cause: error })
    }
    if (superseded()) {
        return null
    }
    // No `bounds`: the store carries its own placement in the GeoZarr `spatial:*` attributes,
    // which ZarrLayer reads, and a catalogue extent given as well would be a second source of truth.
    let layer: ZarrLayer
    try {
        layer = new ZarrLayer({
            id: RASTER_LAYER,
            store,
            variable: style.variable,
            clim: style.clim,
            colormap: style.colormap,
            opacity: 1,
            selector: selectorOf(dimensions),
            zarrVersion: 3,
            ...(style.fillValue !== null && { fillValue: style.fillValue }),
            crs: style.crs,
        })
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
        raster: style,
        dimensions,
        status: '',
        select: (states) => {
            layer.setSelector(selectorOf(states)).catch((error: unknown) => console.error(error))
        },
    }
}

type Style = { sources: Record<string, unknown>; layers: unknown[] }

async function showFeatures(
    map: MapLibreMap,
    read: Collection,
    entry: CatalogEntry,
    superseded: () => boolean,
): Promise<Shown | null> {
    let collection = read
    let style: Style
    try {
        style = await featureStyle(collection, entry.id)
    } catch (error) {
        const styleHref = collection.assets?.style?.href
        if (!styleHref || new URL(styleHref).origin === window.location.origin) {
            throw error
        }
        // A new public grant reaches the bucket's files one by one (instance guide): its collection
        // can answer while its style still refuses. GeoService has both.
        collection = await fetchInstanceCollection(entry.href)
        style = await featureStyle(collection, entry.id)
    }
    if (superseded()) {
        return null
    }
    const tilesHref = collection.assets?.tiles?.href
    if (!tilesHref) {
        throw new Error('This vector dataset has no vector tiles. Refresh it to build them.')
    }
    // The tiles are read from where the collection was: a saved style names the bucket's archive,
    // which refuses for a while after a dataset is made public, when the collection came from GeoService.
    const tiles = `pmtiles://${tilesHref}`
    try {
        for (const [id, source] of Object.entries(style.sources)) {
            const spec = source as { type?: string; url?: string }
            const own = spec.type === 'vector' && spec.url?.startsWith('pmtiles://') ? { ...spec, url: tiles } : spec
            map.addSource(id, own as Parameters<MapLibreMap['addSource']>[1])
        }
        for (const layer of style.layers) {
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
    // The source is who made the data; the instance is listed too, as its processor and host.
    const all = collection.providers ?? []
    const producers = all.filter((p) => p.roles?.includes('producer'))
    const providers = [...new Set((producers.length ? producers : all).map((p) => p.name).filter(Boolean))]
    const count = collection['table:row_count']
    const counted = count == null ? '' : `${count} feature${count === 1 ? '' : 's'}. `
    return {
        kind: 'vector',
        source: providers.join(', ') || '—',
        units: null,
        description: collection.description ?? '',
        licence: licenceOf(collection),
        dimensions: [],
        status: `${counted}Click one to see its name.`,
    }
}

/** A feature collection's style; throws when it cannot be read. */
async function featureStyle(collection: Collection, datasetId: string): Promise<Style> {
    if (!collection.assets?.tiles?.href) {
        throw new Error('This vector dataset has no vector tiles. Refresh it to build them.')
    }
    // A catalog written without GEOSERVICE_BASE_URL has no style, which could name its tiles only
    // relatively; this instance serves it, with the attribution an open licence such as ODbL
    // requires, so a collection is never drawn without it.
    const styleHref =
        collection.assets.style?.href ?? instanceUrl(`/features/${encodeURIComponent(datasetId)}/styles/default.json`)
    try {
        const response = await fetch(styleHref)
        if (!response.ok) {
            throw new Error(`HTTP ${response.status}`)
        }
        return (await response.json()) as Style
    } catch (error) {
        throw new Error(`Failed to load the style: ${(error as Error).message}`, { cause: error })
    }
}

/**
 * The licence a reader may use the data under (CLIM-946). `other` is what an undeclared licence
 * publishes, so it reads "not declared" rather than like the name of a licence.
 */
function licenceOf(collection: Collection): { label: string; href?: string } {
    const link = (collection.links ?? []).find((item) => item.rel === 'license')
    const licence = collection.license
    const label = !licence || licence === 'other' ? (link?.title ?? 'not declared') : licence
    return { label, href: link?.href }
}
