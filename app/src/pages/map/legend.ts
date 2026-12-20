/** 32 stops along a colormap, as a CSS gradient for the legend. */
export function legendGradient(colormap: string[]): string {
    const stops = Array.from({ length: 32 }, (_, i) => colormap[Math.round((i * (colormap.length - 1)) / 31)])
    return `linear-gradient(to right, ${stops.join(', ')})`
}

// A measured range arrives as 36.84123456789; round down the digits and leave a declared 0 or 20 as written.
export const formatLegendValue = new Intl.NumberFormat(undefined, { maximumSignificantDigits: 4 }).format
