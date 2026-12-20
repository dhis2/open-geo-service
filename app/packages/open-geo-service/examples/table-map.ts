import type { Map } from 'maplibre-gl'

declare const map: Map
declare const instance: string

// --8<-- [start:example]
import { featureIdProperty, GeoService } from 'open-geo-service'
import { colorExpression, readFeatureStyle } from 'open-geo-service/maplibre'

const service = new GeoService(instance)
const collection = await service.dataset('district_rainfall')
const style = await service.tableStyle(collection, await service.rows(collection))
if (style) {
    // The feature collection the table reports on, drawn with its own style. A style's tiles
    // are PMTiles: register the pmtiles protocol with MapLibre first.
    const features = await service.dataset(style.collection)
    const { sources, layers } = await readFeatureStyle(service, features)
    for (const [id, source] of Object.entries(sources)) {
        map.addSource(id, source as Parameters<Map['addSource']>[1])
    }
    for (const layer of layers) {
        map.addLayer(layer as Parameters<Map['addLayer']>[0])
    }
    // Each feature coloured by its value at the steps chosen: the latest period at first.
    const { byFeature, colour, legend } = style.values(style.dimensions)
    const id = featureIdProperty(features) ?? 'id'
    map.setPaintProperty('features-fill', 'fill-color', colorExpression(id, byFeature, colour, 'transparent'))
    console.log(legend)
}
// --8<-- [end:example]
