# open-geo-service

Read Open Geo Service's published catalog, rasters, tables and feature collections in the
browser or Node, and style them for a map. Open Geo Service's map and table viewers are built on it.

```bash
npm install open-geo-service
```

```ts
import { GeoService } from 'open-geo-service'

const service = new GeoService('https://example.org/geoservice')
const datasets = await service.datasets()
```

What it offers and how to use it: [JavaScript library](https://open-geo-service.dhis2.org/interfaces/javascript/).

Its version is Open Geo Service's, released with it. It holds no UI components and calls no API
route other than the catalog's files.
