import { readCatalog, readDataset } from '@dhis2/open-geo-service'
import { readRows } from '@dhis2/open-geo-service/parquet'

declare const instance: string
declare const token: string

// --8<-- [start:example]
const headers = { Authorization: `Bearer ${token}` }
const datasets = await readCatalog(instance, { headers })
const rows = await readRows(await readDataset(instance, 'district_rainfall', { headers }), { headers })
// --8<-- [end:example]

console.log(datasets, rows)
