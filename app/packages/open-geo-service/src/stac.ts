import type { TableColumn } from './tables/columns.js'

// The members of the STAC documents these functions read: those any catalog may hold, and the
// `ogs:` fields Open Geo Service adds.

export type StacLink = { rel: string; href?: string; title?: string; type?: string }

export type ClassEntry = { value: number; title?: string; name?: string; description?: string; color_hint?: string }

export type StacAsset = {
    href: string
    type?: string
    roles?: string[]
    'classification:classes'?: ClassEntry[]
}

export type Dimension = {
    type?: string
    values?: (string | number)[]
    extent?: (string | number | null)[]
    step?: string | number | null
    'ogs:control'?: string
}

export type Render = {
    colormap?: Record<string, string>
    rescale?: [number, number][]
    nodata?: number
    'ogs:variable'?: string
}

export type Collection = {
    id?: string
    title?: string
    description?: string
    license?: string
    keywords?: string[]
    providers?: { name?: string; roles?: string[] }[]
    assets?: Record<string, StacAsset>
    links?: StacLink[]
    renders?: { default?: Render }
    'cube:dimensions'?: Record<string, Dimension>
    'cube:variables'?: Record<string, { unit?: string }>
    'proj:code'?: string
    'table:row_count'?: number
    'table:primary_geometry'?: string
    /** What each column of a table or feature collection holds; `ogs:represents` says what it means. */
    'table:columns'?: TableColumn[]
}

export type Kind = 'raster' | 'vector' | 'table'

/** One published dataset: its id, its title in the catalog, its collection's address and its kind. */
export type CatalogEntry = { id: string; title: string; href: string; kind: Kind }
