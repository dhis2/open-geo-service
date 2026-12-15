import chroma from 'chroma-js'
import styles from './ColourRamp.module.css'

// What the server draws a template with no colormap, or one it cannot resolve, in.
const DEFAULT = 'Viridis'
const NAMED = new Map(Object.keys(chroma.brewer).map((name) => [name.toLowerCase(), name]))

/**
 * Colours through a template's `display.colormap`, low end first: a list of colours, or a
 * ColorBrewer name or `viridis`, matched case-insensitively with `_r` for reversed. Anything else
 * draws the default, as the server's thumbnails and map do (docs/extend/raster-data-sources.md).
 */
export function colormapColours(colormap: unknown, count = 5): string[] {
    if (Array.isArray(colormap) && colormap.length >= 2) {
        return colormap.map(String)
    }
    const { name, reversed } = namedColormap(colormap) ?? { name: DEFAULT, reversed: false }
    const colours = chroma.scale(chroma.brewer[name as keyof typeof chroma.brewer]).colors(count)
    return reversed ? colours.reverse() : colours
}

/** The chroma-js colormap a name means, or null for one chroma-js does not know. */
export function namedColormap(colormap: unknown): { name: string; reversed: boolean } | null {
    const spec = typeof colormap === 'string' ? colormap.trim().toLowerCase() : ''
    const reversed = spec.endsWith('_r')
    const name = NAMED.get(reversed ? spec.slice(0, -2) : spec)
    return name ? { name, reversed } : null
}

/** A template's colour scale as a bar, low end left. */
export function ColourRamp({ colormap }: { colormap: unknown }) {
    const colours = colormapColours(colormap)
    return <div className={styles.ramp} style={{ background: `linear-gradient(90deg, ${colours.join(', ')})` }} />
}

/** The colour scale as the pages name it: the colormap's name, or "Custom" for a list of colours. */
export function colormapLabel(colormap: unknown): string {
    return Array.isArray(colormap) ? 'Custom' : typeof colormap === 'string' ? colormap : ''
}
