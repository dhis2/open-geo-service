import { useQuery } from '@tanstack/react-query'
import { api, unwrap } from '../api/client'
import styles from './ColourRamp.module.css'

/**
 * A template's colour scale as a bar, low end left: `display.colormap` is a colormap name (the
 * server resolves it, as for the map and the thumbnails), a list of colours, or absent for the
 * default.
 */
export function ColourRamp({ colormap }: { colormap: unknown }) {
    const listed = Array.isArray(colormap) ? colormap.map(String) : null
    const name = typeof colormap === 'string' && colormap ? colormap : 'default'
    const { data } = useQuery({
        queryKey: ['colormap', name],
        queryFn: () => unwrap(api.GET('/colormaps/{name}', { params: { path: { name } } })),
        enabled: listed === null,
        staleTime: Infinity,
    })
    const colors = listed ?? data?.colors
    if (!colors || colors.length < 2) {
        return null
    }
    return <div className={styles.ramp} style={{ background: `linear-gradient(90deg, ${colors.join(', ')})` }} />
}

/** The colour scale as the pages name it: the colormap's name, or "Custom" for a list of colours. */
export function colormapLabel(colormap: unknown): string {
    return Array.isArray(colormap) ? 'Custom' : typeof colormap === 'string' ? colormap : ''
}
