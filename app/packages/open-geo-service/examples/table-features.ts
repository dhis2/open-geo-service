declare const instance: string

// --8<-- [start:example]
import { featureIdProperty, GeoService } from 'open-geo-service'

const service = new GeoService(instance)
const collection = await service.dataset('district_rainfall')
const style = await service.tableStyle(collection, await service.rows(collection))
if (style) {
    // The features the table reports on, as GeoJSON, each given the colour of its value at the
    // steps chosen: ready for deck.gl's GeoJsonLayer, Leaflet, OpenLayers or an SVG.
    const features = await service.dataset(style.collection)
    const id = featureIdProperty(features) ?? 'id'
    const { colourOf, legend } = style.values(style.dimensions)
    const geojson = await service.features(features)
    const coloured = geojson.features.map((feature) => ({
        ...feature,
        properties: { ...feature.properties, colour: colourOf(String(feature.properties[id])) },
    }))
    console.log(coloured, legend)
}
// --8<-- [end:example]
