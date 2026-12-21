import { GeoService } from 'open-geo-service'

declare const instance: string
declare const token: string
declare const renewed: string

// --8<-- [start:example]
const service = new GeoService(instance, { headers: { Authorization: `Bearer ${token}` } })
const rows = await service.rows(await service.dataset('district_rainfall'))

// When the reader's token is renewed:
service.setHeaders({ Authorization: `Bearer ${renewed}` })
// --8<-- [end:example]

console.log(rows)
