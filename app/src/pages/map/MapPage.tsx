import { useQuery } from '@tanstack/react-query'
import 'maplibre-gl/dist/maplibre-gl.css'
import type { Map as MapLibreMap } from 'maplibre-gl'
import { Fragment, useEffect, useRef, useState, type RefObject } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useExtent } from '../../api/queries'
import { fetchCatalog, missingDatasetMessage, type CatalogEntry } from './catalog'
import { formatLegendValue, legendGradient } from './colours'
import { stepDisplay, type DimensionState } from './dimensions'
import { clearDataset, createMap, MAP_UNAVAILABLE, showDataset, type Shown } from './layers'
import styles from './MapPage.module.css'

type Status = { text: string; error?: boolean }

const PROMPT = 'Select a dataset to visualise it on the map.'

/**
 * The published datasets on a map, from the STAC catalog. `?dataset=<id>` opens it on one
 * dataset, and choosing one writes the parameter back, so the address is a link to what is shown.
 */
export function MapPage() {
    const [params, setParams] = useSearchParams()
    const requested = params.get('dataset') ?? ''
    const catalog = useQuery({ queryKey: ['map-catalog'], queryFn: fetchCatalog })
    const containerRef = useRef<HTMLDivElement>(null)
    const map = useMap(containerRef)
    const entry = catalog.data?.find((item) => item.id === requested)
    const shown = useShownDataset(map.ready, entry, catalog.data ?? [])
    // A link to a dataset the catalog does not hold says why.
    const missing = useQuery({
        queryKey: ['map-missing', requested],
        queryFn: () => missingDatasetMessage(requested),
        enabled: Boolean(requested) && catalog.isSuccess && !entry,
    })

    const status: Status = map.unavailable
        ? { text: MAP_UNAVAILABLE, error: true }
        : catalog.isPending
          ? { text: 'Loading datasets...' }
          : catalog.isError
            ? { text: `Failed to load catalog: ${catalog.error.message}`, error: true }
            : requested && !entry
              ? missing.data
                  ? { text: missing.data, error: true }
                  : { text: '' }
              : catalog.data.length === 0
                ? { text: 'No published datasets found. Ingest and publish a dataset first.' }
                : entry
                  ? shown.status
                  : { text: PROMPT }

    const choose = (id: string) => setParams(id ? { dataset: id } : {}, { replace: true })

    return (
        <div className={styles.container}>
            <div ref={containerRef} className={styles.map} />
            <div className={styles.panel}>
                <DatasetSelect entries={catalog.data ?? []} value={entry ? requested : ''} onChange={choose} />
                {shown.view && <DatasetDetails view={shown.view} onSelect={shown.select} />}
                {entry && (
                    <Link className={styles.datasetLink} to={`/datasets/${encodeURIComponent(entry.id)}`}>
                        About this dataset
                    </Link>
                )}
                {shown.view?.legend && <Legend view={shown.view} />}
                {map.noBasemap && (
                    <div className={styles.status}>
                        The base map could not be loaded, so the data is drawn without one.
                    </div>
                )}
                {status.text && (
                    <div className={status.error ? `${styles.status} ${styles.error}` : styles.status} role="status">
                        {status.text}
                    </div>
                )}
            </div>
        </div>
    )
}

/** The MapLibre map in the page, built once the instance's extent is known; `ready` once its style has loaded. */
function useMap(containerRef: RefObject<HTMLDivElement | null>) {
    const extent = useExtent()
    const [ready, setReady] = useState<MapLibreMap | null>(null)
    const [unavailable, setUnavailable] = useState(false)
    const [noBasemap, setNoBasemap] = useState(false)
    const settled = !extent.isPending
    const bbox = extent.data?.bbox
    useEffect(() => {
        const container = containerRef.current
        if (!settled || !container) {
            return
        }
        const created = createMap(
            container,
            bbox,
            () => setUnavailable(true),
            () => setNoBasemap(true),
        )
        // Not `isStyleLoaded()`: that is false again while basemap tiles load, long after `load`.
        created?.once('load', () => setReady(created))
        return () => {
            setReady(null)
            created?.remove()
        }
        // The map is built once, on the extent the instance had when the page opened.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [settled])
    return { ready, unavailable, noBasemap }
}

/**
 * The dataset on the map and what the panel says about it. Choosing another takes the first down
 * and marks its load superseded, so a slow one never adds its layer after the newer one.
 */
function useShownDataset(map: MapLibreMap | null, entry: CatalogEntry | undefined, catalog: CatalogEntry[]) {
    // Kept with the collection it is about, so a dataset still loading shows as loading.
    const [shown, setShown] = useState<{ href: string; view: Shown | null; status: Status } | null>(null)
    const debounce = useRef<ReturnType<typeof setTimeout>>(undefined)
    const href = entry?.href
    useEffect(() => {
        if (!map || !entry || !href) {
            return
        }
        let superseded = false
        showDataset(map, entry, catalog, () => superseded).then(
            (view) => {
                if (!superseded && view) {
                    setShown({ href, view, status: { text: view.status } })
                }
            },
            (error: Error) => {
                if (!superseded) {
                    setShown({ href, view: null, status: { text: error.message, error: true } })
                }
            },
        )
        return () => {
            superseded = true
            clearTimeout(debounce.current)
            clearDataset(map)
            setShown(null)
        }
        // A new entry object for the same collection is the same dataset.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [map, href])

    const current = shown && shown.href === href ? shown : null
    const view = current?.view ?? null

    /** Moves one axis to step `index`; the map follows once the reader pauses on a step. */
    const select = (key: string, index: number) => {
        if (!current || !view) {
            return
        }
        const dimensions = view.dimensions.map((state) => (state.key === key ? { ...state, index } : state))
        setShown({ ...current, view: { ...view, dimensions } })
        clearTimeout(debounce.current)
        debounce.current = setTimeout(() => {
            // A table gives back the legend and units of its new values; kept only while it is still shown.
            const changed = view.select?.(dimensions)
            if (changed) {
                setShown((latest) =>
                    latest?.href === current.href
                        ? {
                              ...latest,
                              view: latest.view && { ...latest.view, ...changed },
                              status: { text: changed.status },
                          }
                        : latest,
                )
            }
        }, 150)
    }
    return { view, status: current?.status ?? { text: 'Loading...' }, select }
}

function DatasetSelect({
    entries,
    value,
    onChange,
}: {
    entries: CatalogEntry[]
    value: string
    onChange: (id: string) => void
}) {
    const groups = (
        [
            ['Raster', 'raster'],
            ['Vector', 'vector'],
            ['Table', 'table'],
        ] as const
    )
        .map(([label, kind]) => [label, entries.filter((entry) => entry.kind === kind)] as const)
        .filter(([, list]) => list.length)
    const options = (list: CatalogEntry[]) =>
        list.map((entry) => (
            <option key={entry.href} value={entry.id}>
                {entry.title}
            </option>
        ))
    return (
        <div className={styles.section}>
            <label htmlFor="dataset-select">Dataset</label>
            <select id="dataset-select" value={value} onChange={(event) => onChange(event.target.value)}>
                <option value="">Select dataset...</option>
                {/* Grouped only when there is more than one kind. */}
                {groups.length > 1
                    ? groups.map(([label, list]) => (
                          <optgroup key={label} label={label}>
                              {options(list)}
                          </optgroup>
                      ))
                    : options(entries)}
            </select>
        </div>
    )
}

function DatasetDetails({ view, onSelect }: { view: Shown; onSelect: (key: string, index: number) => void }) {
    const stepping = view.dimensions.filter((state) => state.count > 1)
    const pinned = view.dimensions.filter((state) => state.count === 1 && state.key === 'reference_time')
    return (
        <>
            {stepping.length > 0 && (
                <div className={styles.section}>
                    {stepping.map((state) => (
                        <DimensionControl key={state.key} state={state} states={view.dimensions} onSelect={onSelect} />
                    ))}
                </div>
            )}
            <dl className={styles.meta}>
                {/* A single-step axis gets no control, but a forecast's issue time says which
                    run is on screen, so a lone one is shown here. */}
                {pinned.map((state) => (
                    <Fragment key={state.key}>
                        <dt>{state.label}</dt>
                        <dd>{stepDisplay(state, 0)}</dd>
                    </Fragment>
                ))}
                <dt>Source</dt>
                <dd>{view.source}</dd>
                {view.units !== null && (
                    <>
                        <dt>Units</dt>
                        <dd>{view.units || '—'}</dd>
                    </>
                )}
                <dt>Licence</dt>
                <dd>
                    {view.licence.href ? (
                        <a href={view.licence.href} target="_blank" rel="noopener noreferrer">
                            {view.licence.label}
                        </a>
                    ) : (
                        view.licence.label
                    )}
                </dd>
            </dl>
            {view.description && <p className={styles.description}>{view.description}</p>}
        </>
    )
}

function DimensionControl({
    state,
    states,
    onSelect,
}: {
    state: DimensionState
    states: DimensionState[]
    onSelect: (key: string, index: number) => void
}) {
    const id = `dimension-${state.key}`
    return (
        <div className={styles.dimension}>
            <div className={styles.dimensionHeader}>
                <label htmlFor={id}>{state.label}</label>
                {state.control === 'slider' && (
                    <span className={styles.count}>
                        {state.index + 1} / {state.count}
                    </span>
                )}
            </div>
            {state.control === 'slider' ? (
                <>
                    <div className={styles.stepValue}>{stepDisplay(state, state.index, states)}</div>
                    <input
                        id={id}
                        type="range"
                        min={0}
                        max={state.count - 1}
                        step={1}
                        value={state.index}
                        onChange={(event) => onSelect(state.key, Number(event.target.value))}
                    />
                </>
            ) : (
                <select
                    id={id}
                    value={state.index}
                    onChange={(event) => onSelect(state.key, Number(event.target.value))}
                >
                    {Array.from({ length: state.count }, (_, i) => (
                        <option key={i} value={i}>
                            {stepDisplay(state, i, states)}
                        </option>
                    ))}
                </select>
            )}
        </div>
    )
}

function Legend({ view }: { view: Shown }) {
    const style = view.legend
    if (!style) {
        return null
    }
    return (
        <div className={styles.section}>
            <span className={styles.sectionLabel}>Legend</span>
            {style.classes.length ? (
                <ul className={styles.classes}>
                    {style.classes.map((entry, i) => (
                        <li key={entry.value}>
                            <span className={styles.swatch} style={{ background: style.classColours[i] }} />
                            {entry.description ?? entry.name ?? String(entry.value)}
                        </li>
                    ))}
                </ul>
            ) : (
                <>
                    <div className={styles.legendBar} style={{ background: legendGradient(style.colormap) }} />
                    <div className={styles.legendLabels}>
                        <span>{formatLegendValue(style.clim[0])}</span>
                        <span>{formatLegendValue(style.clim[1])}</span>
                    </div>
                    {style.units && <div className={styles.legendUnits}>({style.units})</div>}
                </>
            )}
        </div>
    )
}
