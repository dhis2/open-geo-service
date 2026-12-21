import { GeoService } from 'open-geo-service'

declare const instance: string

// --8<-- [start:example]
const service = new GeoService(instance)
const rainfall = await service.dataset('chirps3_precipitation_monthly')
// The latest month's rainfall in Freetown, in the raster's units; null where the raster has no value.
const mm = await service.valueAt(rainfall, [-13.23, 8.48])
// The same month at several places at once, in their order, such as every health facility.
const facilities: [number, number][] = [
    [-13.23, 8.48],
    [-11.74, 7.96],
    [-12.05, 8.88],
]
const values = await service.valuesAt(rainfall, facilities)
// --8<-- [end:example]

console.log(mm, values)
