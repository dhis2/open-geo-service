import type { Map } from 'maplibre-gl'

declare const map: Map
declare const instance: string
declare const headers: Record<string, string>

// --8<-- [start:example]
import { ZarrLayer } from '@carbonplan/zarr-layer'
import { GeoService, rasterSource, rasterStyle } from 'open-geo-service'
import { selectorOf, zarrLayerOptions } from 'open-geo-service/maplibre'
import { HttpStorage, IcechunkStore } from 'icechunk-js'

const service = new GeoService(instance)
const collection = await service.dataset('chirps3_precipitation_daily')
const { dimensions } = rasterStyle(collection)
const { repository, branch } = rasterSource(collection)
// For a restricted raster, open the repository with the reader's token:
// IcechunkStore.open(new HttpStorage(repository, { headers }), { branch })
const store = await IcechunkStore.open(repository, { branch })
const layer = new ZarrLayer({ id: 'raster', store, ...zarrLayerOptions(collection, dimensions) })
map.addLayer(layer)

// When the reader picks another step, such as the first day:
dimensions[0]!.index = 0
await layer.setSelector(selectorOf(dimensions))
// --8<-- [end:example]

console.log(new HttpStorage(repository, { headers }))
