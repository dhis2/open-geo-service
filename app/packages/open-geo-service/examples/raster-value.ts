import { GeoService } from 'open-geo-service'

declare const instance: string

// --8<-- [start:example]
const service = new GeoService(instance)
const rainfall = await service.dataset('chirps3_precipitation_monthly')
// The latest month's rainfall in Freetown, in the raster's units; null where the raster has no value.
const mm = await service.valueAt(rainfall, [-13.23, 8.48])
// --8<-- [end:example]

console.log(mm)
