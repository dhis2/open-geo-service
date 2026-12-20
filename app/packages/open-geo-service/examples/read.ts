// Examples on the JavaScript library page, included from here so the type check covers them.
// --8<-- [start:example]
import { readCatalog, readDataset } from '@dhis2/open-geo-service'
import { readFeatures, readRows } from '@dhis2/open-geo-service/parquet'

const instance = 'https://geoservice.example.org'

// Every published dataset: [{ id: 'districts', title: 'Districts', href: '…/collection.json', kind: 'vector' }, …]
const datasets = await readCatalog(instance)

// A feature collection's features as GeoJSON, and a table's rows.
const districts = await readFeatures(await readDataset(instance, 'districts'))
const rainfall = await readRows(await readDataset(instance, 'district_rainfall'))
// --8<-- [end:example]

console.log(datasets, districts, rainfall)
