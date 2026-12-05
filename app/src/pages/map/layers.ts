import { ZarrLayer } from '@carbonplan/zarr-layer'
import { IcechunkStore } from 'icechunk-js'
import { addProtocol, Map as MapLibreMap, Popup, setWorkerUrl, type MapLayerMouseEvent } from 'maplibre-gl'
// MapLibre finds its worker beside its own file, which a bundle moves; this is the worker built
// for the app, with the code it shares with MapLibre inlined.
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url'
import { Protocol as PMTilesProtocol } from 'pmtiles'
import { ApiError } from '../../api/client'
import { instanceUrl } from '../../app/config'
import {
    type CatalogEntry,
    type Collection,
    fetchCollection,
    fetchInstanceCollection,
    fetchJson,
    type Kind,
} from './catalog'
import { formatLegendValue, type LegendStyle, rasterStyle, valueScale } from './colours'
import { dimensionStates, selectorOf, type DimensionState } from './dimensions'
import {
    choicesOf,
    classNames,
    colorExpression,
    collectionsOf,
    columnMeanings,
    periodsOf,
    type Row,
    type Selection,
    valueRange,
    valuesByFeature,
    valueUnit,
} from './tables'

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

function featureLabel(properties: Record<string, unknown>): string {
    if (properties.name) {
        return String(properties.name)
    }
    const text = Object.values(properties).find((value) => typeof value === 'string' && value)
    return typeof text === 'string' ? text : ''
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
    /** The status says why the dataset is not drawn, while its controls stay to choose another collection. */
    failed?: boolean
    /**
     * Moves the dataset to the steps chosen: a raster's selector, or a table's colours. A table
     * gives back what its new values change in the panel.
     */
    select?: (states: DimensionState[]) => void | Promise<Pick<Shown, 'units' | 'legend' | 'status'> | null>
}

/** Whether a read was refused: the catalogs list a restricted dataset to everyone, but only its readers may open it. */
function restricted(error: unknown): boolean {
    return error instanceof ApiError && (error.status === 401 || error.status === 403)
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
        return showTable(map, collection, entry.id, catalog, superseded)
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
    // A raster is read from its Icechunk repository (CLIM-1580): the browser resolves chunks from
    // the manifests itself, so a bucket or CDN can serve the files too. `main` is what GeoService serves; `ingest` can hold a sync in progress.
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

type FeatureStyle = { sources: Record<string, unknown>; layers: unknown[]; tiles: string }

/**
 * A feature collection's style, with the tiles it is drawn from; throws when it cannot be drawn.
 * Read from GeoService when the bucket's copy refuses: a new public grant reaches the bucket's
 * files one by one (instance guide), so its collection can answer while its style still refuses.
 */
async function featureStyle(collection: Collection, entry: CatalogEntry): Promise<FeatureStyle> {
    try {
        return await styleOf(collection, entry.id)
    } catch (error) {
        const styleHref = collection.assets?.style?.href
        if (!styleHref || new URL(styleHref).origin === window.location.origin) {
            throw error
        }
        return styleOf(await fetchInstanceCollection(entry.href), entry.id)
    }
}

async function styleOf(collection: Collection, datasetId: string): Promise<FeatureStyle> {
    if (!collection.assets?.tiles?.href) {
        throw new Error('This vector dataset has no vector tiles. Refresh it to build them.')
    }
    // A catalog written without GEOSERVICE_BASE_URL has no style, which could name its tiles only
    // relatively; this instance serves it, with the attribution an open licence such as ODbL
    // requires, so a collection is never drawn without it.
    const styleHref =
        collection.assets.style?.href ?? instanceUrl(`/features/${encodeURIComponent(datasetId)}/styles/default.json`)
    let style: { sources: Record<string, unknown>; layers: unknown[] }
    try {
        style = await fetchJson<typeof style>(styleHref)
    } catch (error) {
        throw new Error(`Failed to load the style: ${(error as Error).message}`, { cause: error })
    }
    // The tiles are read from where the collection was: a saved style names the bucket's archive,
    // which refuses for a while after a dataset is made public, when the collection came from GeoService.
    return { ...style, tiles: `pmtiles://${collection.assets.tiles.href}` }
}

function addStyle(map: MapLibreMap, { sources, layers, tiles }: FeatureStyle): void {
    try {
        for (const [id, source] of Object.entries(sources)) {
            const spec = source as { type?: string; url?: string }
            const own = spec.type === 'vector' && spec.url?.startsWith('pmtiles://') ? { ...spec, url: tiles } : spec
            map.addSource(id, own as Parameters<MapLibreMap['addSource']>[1])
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
 * A table dataset over the feature collection its rows report on (CLIM-2126): each feature
 * coloured by its value for one period, with a slider over the periods and a dropdown for each
 * other choice its rows hold (the collection, the value column, a class). Every row is read once;
 * the controls only recolour the tiles, except a change of collection, which draws that one.
 */
async function showTable(
    map: MapLibreMap,
    collection: Collection,
    datasetId: string,
    catalog: CatalogEntry[],
    superseded: () => boolean,
): Promise<Shown | null> {
    const meanings = columnMeanings(collection)
    let rows: Row[]
    try {
        rows = (await fetchJson<{ items: Row[] }>(instanceUrl(`/tables/${encodeURIComponent(datasetId)}/rows`))).items
    } catch (error) {
        throw new Error(`Failed to load the table's rows: ${(error as Error).message}`, { cause: error })
    }
    const names = classNames(await sourceRasters(collection))
    if (superseded()) {
        return null
    }
    const periods = periodsOf(rows, meanings)
    const collections = collectionsOf(rows, meanings)
    const values = meanings.values
    const choices = choicesOf(rows, meanings)
    const base = {
        kind: 'table' as const,
        source: sourceOf(collection),
        description: collection.description ?? '',
        licence: licenceOf(collection),
    }
    if (!periods.length || !collections.length) {
        return { ...base, units: '', dimensions: [], status: 'This table has no rows to draw yet.' }
    }
    const dropdown = (key: string, label: string, steps: (string | number)[]): DimensionState => ({
        key,
        label,
        steps,
        control: 'dropdown',
        count: steps.length,
        index: 0,
    })
    const dimensions: DimensionState[] = [
        {
            key: 'period',
            label: 'Period',
            steps: periods.map((period) => period.label),
            control: 'slider',
            count: periods.length,
            index: periods.length - 1,
        },
        ...(collections.length > 1 ? [dropdown('collection', 'Feature collection', collections.map(String))] : []),
        ...(values.length > 1 ? [dropdown('value', 'Value', values)] : []),
        // A class code reads as its name, from the categorical raster the table was computed from.
        ...choices.map((choice) =>
            dropdown(
                `choice:${choice.column}`,
                columnLabel(choice.column),
                choice.values.map((v) => (v === null ? '(none)' : (names.get(String(v)) ?? v))),
            ),
        ),
    ]
    const selectionOf = (states: DimensionState[]): Selection => {
        const at = (key: string) => states.find((state) => state.key === key)?.index ?? 0
        return {
            period: periods[at('period')]?.start ?? null,
            collection: collections[at('collection')] ?? null,
            value: values[at('value')] ?? '',
            choices: Object.fromEntries(
                choices.map((choice) => [choice.column, choice.values[at(`choice:${choice.column}`)] ?? null]),
            ),
        }
    }
    // Its colours, decided by GeoService once for every client: its source raster's, or viridis.
    const colours = Object.values(collection.renders?.default?.colormap ?? {})
    const paint = (selection: Selection, idProperty: string): Pick<Shown, 'units' | 'legend'> => {
        const byFeature = valuesByFeature(rows, meanings, selection)
        const range = valueRange(rows, meanings, selection) ?? [0, 1]
        const units = valueUnit(collection, rows, meanings, selection.value)
        const scale = valueScale(colours, range)
        const colour = (value: number) => scale(value).hex()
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
        }
        featureValues.set(map, (properties) => {
            const value = byFeature.get(String(properties[idProperty]))
            return value === undefined ? 'no value' : `${formatLegendValue(value)}${units ? ` ${units}` : ''}`
        })
        return { units, legend: { colormap: scale.colors(32), clim: range, classes: [], classColours: [], units } }
    }

    const prompt = 'Click a feature to see its value.'
    // The collection drawn, and the tile property its features are identified by; none while the
    // one chosen cannot be drawn, so choosing any collection again draws it.
    let drawn: { collection: Selection['collection']; idProperty: string } | null = null
    let generation = 0
    const select = async (states: DimensionState[]) => {
        const selection = selectionOf(states)
        // Only the latest selection is drawn: returning to the collection drawn drops one still loading.
        const mine = ++generation
        const stale = () => superseded() || mine !== generation
        if (selection.collection !== drawn?.collection) {
            let idProperty: string | null
            try {
                idProperty = await showTableFeatures(map, catalog, String(selection.collection), stale)
            } catch (error) {
                // A later selection has the panel now; its message is not replaced by this failure.
                if (stale()) {
                    return null
                }
                // The map shows what the controls say: nothing of the collection that failed.
                clearFeatures(map)
                drawn = null
                throw error
            }
            if (!idProperty) {
                return null
            }
            drawn = { collection: selection.collection, idProperty }
        }
        return { ...paint(selection, drawn.idProperty), status: prompt }
    }
    try {
        const first = await select(dimensions)
        if (!first) {
            return null
        }
        return { ...base, ...first, dimensions, select }
    } catch (error) {
        // With another collection to choose, the table stays open with its controls.
        if (collections.length < 2 || superseded()) {
            throw error
        }
        return { ...base, units: '', dimensions, status: (error as Error).message, failed: true, select }
    }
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
    const idColumn = (features['table:columns'] ?? []).find(
        (column) => column['ogs:represents'] === 'feature_id' && column['ogs:key'],
    )
    if (!idColumn) {
        throw new Error(`The feature collection "${collectionId}" does not say which property identifies a feature.`)
    }
    // Read before the collection drawn now is taken down, so a failure never leaves it half replaced.
    const style = await featureStyle(features, entry)
    if (superseded()) {
        return null
    }
    clearFeatures(map)
    addStyle(map, style)
    return idColumn.name
}

/** The rasters a table was computed from, its `derived_from` links that lead to a datacube; one that cannot be read is left out. */
async function sourceRasters(collection: Collection): Promise<Collection[]> {
    const links = (collection.links ?? []).filter((link) => link.rel === 'derived_from' && link.href)
    const read = await Promise.all(links.map((link) => fetchJson<Collection>(link.href ?? '').catch(() => null)))
    return read.filter((raster): raster is Collection =>
        Boolean(raster?.['cube:dimensions'] && raster['cube:variables']),
    )
}

function columnLabel(name: string): string {
    return name.charAt(0).toUpperCase() + name.slice(1).replace(/_/g, ' ')
}

/** Who made the data; the instance is listed too, as its processor and host. */
function sourceOf(collection: Collection): string {
    const all = collection.providers ?? []
    const producers = all.filter((p) => p.roles?.includes('producer'))
    return [...new Set((producers.length ? producers : all).map((p) => p.name).filter(Boolean))].join(', ') || '—'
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
