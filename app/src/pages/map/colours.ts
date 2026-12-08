import chroma from 'chroma-js'
import type { ClassEntry, Collection } from './catalog'

/** How a raster is drawn: its colours and value range, or its classes, and how its legend reads. */
export type RasterStyle = {
    colormap: string[]
    clim: [number, number]
    classes: ClassEntry[]
    classColours: string[]
    variable: string
    units: string
    fillValue: number | null
    crs: string
}

// A class without a `color_hint` takes the next colour of a categorical palette, so neighbouring
// codes are told apart rather than shaded.
const CLASS_PALETTE = chroma.brewer.Set3

function classColours(classes: ClassEntry[]): string[] {
    return classes.map((c, i) =>
        c.color_hint ? `#${c.color_hint}` : (CLASS_PALETTE[i % CLASS_PALETTE.length] ?? '#999999'),
    )
}

/**
 * One colormap entry per integer from the lowest code to the highest, and a range half a code
 * wider on each side, put every code on the centre of its own entry. ZarrLayer samples the
 * colormap with linear filtering, and a centre is where a colour is exact, so no code is blended
 * with its neighbour. An integer between two codes is no class and takes the colour below it.
 */
export function classColormap(
    classes: ClassEntry[],
    colours: string[],
): { colormap: string[]; clim: [number, number] } {
    const byValue = new Map(classes.map((c, i) => [c.value, colours[i] ?? '#999999']))
    const lo = Math.min(...byValue.keys())
    const hi = Math.max(...byValue.keys())
    const colormap: string[] = []
    let colour = byValue.get(lo) ?? '#999999'
    for (let value = lo; value <= hi; value++) {
        colour = byValue.get(value) ?? colour
        colormap.push(colour)
    }
    return { colormap, clim: [lo - 0.5, hi + 0.5] }
}

/** A raster collection's style, from its `icechunk` asset and its default render. */
export function rasterStyle(collection: Collection): RasterStyle {
    const render = collection.renders?.default ?? {}
    const classes = collection.assets?.icechunk?.['classification:classes'] ?? []
    const colours = classColours(classes)
    const { colormap, clim } = classes.length
        ? classColormap(classes, colours)
        : {
              // The server resolves the template's colormap to its colours, keyed 0-255, so the
              // map never looks a colormap name up itself.
              colormap: render.colormap
                  ? Object.values(render.colormap)
                  : chroma.scale(chroma.brewer.Viridis).colors(256),
              // No rescale until the dataset has a declared or measured range.
              clim: render.rescale?.[0] ?? ([0, 100] as [number, number]),
          }
    const variable = render['ogs:variable'] ?? Object.keys(collection['cube:variables'] ?? {})[0] ?? 'data'
    // CRS84 in any of its spellings is geographic WGS84, given as a code ZarrLayer knows. Any other
    // code it cannot resolve falls back to the store's own `proj:wkt2` (shared/crs.py).
    let crs = collection['proj:code'] ?? 'EPSG:4326'
    if (
        crs
            .toUpperCase()
            .replace(/[^A-Z0-9]/g, '')
            .endsWith('CRS84')
    ) {
        crs = 'EPSG:4326'
    }
    return {
        colormap,
        clim,
        classes,
        classColours: colours,
        variable,
        units: collection['cube:variables']?.[variable]?.unit ?? '',
        fillValue: render.nodata ?? null,
        crs,
    }
}

/** A continuous scale over `range` in the colours given, else viridis; a range of one value is widened. */
export function valueScale(colours: string[], [lo, hi]: [number, number]): chroma.Scale {
    return chroma.scale(colours.length ? colours : chroma.brewer.Viridis).domain(lo === hi ? [lo, lo + 1] : [lo, hi])
}

/** How a legend reads: a colour bar over a range, or one entry per class. */
export type LegendStyle = Pick<RasterStyle, 'colormap' | 'clim' | 'classes' | 'classColours' | 'units'>

/** 32 stops along a colormap, as a CSS gradient for the legend. */
export function legendGradient(colormap: string[]): string {
    const stops = Array.from({ length: 32 }, (_, i) => colormap[Math.round((i * (colormap.length - 1)) / 31)])
    return `linear-gradient(to right, ${stops.join(', ')})`
}

// A measured range arrives as 36.84123456789; round down the digits and leave a declared 0 or 20 as written.
export const formatLegendValue = new Intl.NumberFormat(undefined, { maximumSignificantDigits: 4 }).format
