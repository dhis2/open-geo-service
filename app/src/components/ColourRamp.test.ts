import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { expect, test } from 'vitest'
import { colormapColours, namedColormap } from './ColourRamp'

const RASTERS = join(__dirname, '../../../open_geo_service/plugins/rasters')

test('draws every built-in template colormap by name, as the server resolves it', () => {
    const names = readdirSync(RASTERS)
        .filter((file) => file.endsWith('.yaml'))
        .flatMap((file) => [...readFileSync(join(RASTERS, file), 'utf8').matchAll(/^\s*colormap:\s*([\w-]+)\s*$/gm)])
        .map((match) => match[1])
    expect(names.length).toBeGreaterThan(0)
    // A name chroma-js lacks would draw viridis here while the map and thumbnail draw it right.
    expect(names.filter((name) => namedColormap(name) === null)).toEqual([])
    // The same ColorBrewer colours matplotlib gives, reversed by `_r`, and a list as written.
    expect(colormapColours('blues', 3)).toEqual(['#f7fbff', '#6baed6', '#08306b'])
    expect(colormapColours('Blues_r', 3)).toEqual(['#08306b', '#6baed6', '#f7fbff'])
    expect(colormapColours(['#000000', '#ffffff'])).toEqual(['#000000', '#ffffff'])
    expect(colormapColours(undefined, 2)).toEqual(['#440154', '#fee825'])
})
