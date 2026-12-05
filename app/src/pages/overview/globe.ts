import { WORLD_LAND } from './worldLand'

// The extent on a piece of the globe, drawn as the server-rendered overview drew it
// (`_extent_globe` in system/templates.py): an orthographic view centred on the extent, zoomed so
// the sphere's edge stays outside the frame and the page shows a region rather than a ball.

type Point = [number, number]

export const GLOBE_WIDTH = 144
export const GLOBE_HEIGHT = 100
const RADIUS = 48
// Below this the sphere's edge enters the corners (half-diagonal 87.7 against 48 * 1.85).
const MIN_ZOOM = 1.85
// Hidden vertices go out to the limb; two of them further apart than this are joined by an arc,
// since the straight chord between them can dip back into the frame.
const LIMB_STEP = (4 * Math.PI) / 180

const radians = (degrees: number) => (degrees * Math.PI) / 180

export type Globe = { land: string; extent: string }

/** The globe for a bounding box, or null when the box is not a usable extent. */
export function globe(bbox: readonly number[]): Globe | null {
    const [xmin, ymin, xmax, ymax] = bbox
    if (
        bbox.length !== 4 ||
        xmin === undefined ||
        ymin === undefined ||
        xmax === undefined ||
        ymax === undefined ||
        !(xmax > xmin) ||
        !(ymax > ymin)
    ) {
        return null
    }
    const lon0 = (xmin + xmax) / 2
    const lat0 = (ymin + ymax) / 2
    const scale = RADIUS * zoom(xmax - xmin, ymax - ymin, lat0)
    const land = WORLD_LAND.map((ring) => landPath(ring, lon0, lat0, scale)).join('')
    // Only while the whole extent is on the visible face: an extent wider than a hemisphere has
    // no outline there, and a globe that already shows all of it needs no box.
    const outline = densify(xmin, ymin, xmax, ymax)
    const extent = outline.some(([lon, lat]) => sphere(lon, lat, lon0, lat0)[2])
        ? ''
        : path(
              outline.map(([lon, lat]) => project(lon, lat, lon0, lat0, scale)),
              true,
          )
    return { land, extent }
}

/** Magnified so the extent sits in its region: at most about 40 degrees of longitude either side. */
function zoom(width: number, height: number, latitude: number): number {
    const span = Math.max(width * Math.cos(radians(latitude)), height, 0.5)
    return Math.max(MIN_ZOOM, Math.min((0.1 * 180) / span, 2.2))
}

/** Orthographic (x, y) on the unit sphere, and whether the point is beyond the horizon. */
function sphere(lon: number, lat: number, lon0: number, lat0: number): [number, number, boolean] {
    const lam = radians(lon - lon0)
    const phi = radians(lat)
    const phi0 = radians(lat0)
    const cosC = Math.sin(phi0) * Math.sin(phi) + Math.cos(phi0) * Math.cos(phi) * Math.cos(lam)
    const x = Math.cos(phi) * Math.sin(lam)
    const y = Math.cos(phi0) * Math.sin(phi) - Math.sin(phi0) * Math.cos(phi) * Math.cos(lam)
    return [x, y, cosC <= 0]
}

function onFrame(x: number, y: number, scale: number): Point {
    return [GLOBE_WIDTH / 2 + scale * x, GLOBE_HEIGHT / 2 - scale * y]
}

/** Projected onto the frame, a point beyond the horizon pushed out to the limb on its own azimuth. */
function project(lon: number, lat: number, lon0: number, lat0: number, scale: number): Point {
    const [x, y, hidden] = sphere(lon, lat, lon0, lat0)
    const r = hidden ? Math.hypot(x, y) || 1 : 1
    return onFrame(x / r, y / r, scale)
}

/** Points along the limb from azimuth `start` to `end`, the short way round. */
function limbArc(start: number, end: number, scale: number): Point[] {
    const delta = mod(end - start + Math.PI, 2 * Math.PI) - Math.PI
    const steps = Math.trunc(Math.abs(delta) / LIMB_STEP)
    const points: Point[] = []
    for (let i = 1; i < steps; i++) {
        const angle = start + (delta * i) / steps
        points.push(onFrame(Math.cos(angle), Math.sin(angle), scale))
    }
    return points
}

/** One coastline ring, its hidden part laid along the limb; dropped when none of it is visible. */
function landPath(ring: Point[], lon0: number, lat0: number, scale: number): string {
    const placed = ring.map(([lon, lat]) => sphere(lon, lat, lon0, lat0))
    if (placed.every(([, , hidden]) => hidden)) {
        return ''
    }
    const points: Point[] = []
    let previous: number | null = null
    for (const [x, y, hidden] of placed) {
        if (!hidden) {
            points.push(onFrame(x, y, scale))
            previous = null
            continue
        }
        const azimuth = Math.atan2(y, x)
        if (previous !== null) {
            points.push(...limbArc(previous, azimuth, scale))
        }
        points.push(onFrame(Math.cos(azimuth), Math.sin(azimuth), scale))
        previous = azimuth
    }
    return path(points, true)
}

function path(points: Point[], close: boolean): string {
    if (points.length < 2) {
        return ''
    }
    return 'M' + points.map(([x, y]) => `${x.toFixed(1)} ${y.toFixed(1)}`).join('L') + (close ? 'Z' : '')
}

/** The box as a ring with points along each side, so its edges bend with the sphere. */
function densify(xmin: number, ymin: number, xmax: number, ymax: number, steps = 24): Point[] {
    const ring: Point[] = []
    for (let i = 0; i < steps; i++) ring.push([xmin + ((xmax - xmin) * i) / steps, ymin])
    for (let i = 0; i < steps; i++) ring.push([xmax, ymin + ((ymax - ymin) * i) / steps])
    for (let i = 0; i < steps; i++) ring.push([xmax - ((xmax - xmin) * i) / steps, ymax])
    for (let i = 0; i < steps; i++) ring.push([xmin, ymax - ((ymax - ymin) * i) / steps])
    return ring
}

/** Python's `%`: the result takes the divisor's sign. */
function mod(value: number, divisor: number): number {
    return ((value % divisor) + divisor) % divisor
}
