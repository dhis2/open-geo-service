// Examples on the JavaScript library page, included from here so the type check covers them.
// --8<-- [start:example]
import { GeoService } from 'open-geo-service'

const service = new GeoService('https://geoservice.example.org')

// Every published dataset: [{ id: 'districts', title: 'Districts', href: '…/collection.json', kind: 'vector' }, …]
const datasets = await service.datasets()

// A feature collection's features as GeoJSON, and a table's rows.
const districts = await service.features(await service.dataset('districts'))
const rainfall = await service.rows(await service.dataset('district_rainfall'))
// --8<-- [end:example]

console.log(datasets, districts, rainfall)
