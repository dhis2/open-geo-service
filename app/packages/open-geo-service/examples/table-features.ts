declare const instance: string

// --8<-- [start:example]
import { featureIdProperty, readDataset, tableStyle } from 'open-geo-service'
import { readFeatures, readRows } from 'open-geo-service/parquet'

const collection = await readDataset(instance, 'district_rainfall')
const style = tableStyle(collection, await readRows(collection))
if (style) {
    // The features the table reports on, as GeoJSON, each given the colour of its value at the
    // steps chosen: ready for deck.gl's GeoJsonLayer, Leaflet, OpenLayers or an SVG.
    const features = await readDataset(instance, style.collection)
    const id = featureIdProperty(features) ?? 'id'
    const { colourOf, legend } = style.values(style.dimensions)
    const geojson = await readFeatures(features)
    const coloured = geojson.features.map((feature) => ({
        ...feature,
        properties: { ...feature.properties, colour: colourOf(String(feature.properties[id])) },
    }))
    console.log(coloured, legend)
}
// --8<-- [end:example]
