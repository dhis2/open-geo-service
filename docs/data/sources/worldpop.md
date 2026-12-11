# WorldPop: population

WorldPop Global2 provides gridded population estimates and projections at 100 m resolution. Each raster year represents estimated residential population counts. Years up to and including the present are backward-modelled estimates; years beyond the present are forward projections.

| Property               | Value                                                                |
| ---------------------- | -------------------------------------------------------------------- |
| **Dataset ID**         | `worldpop_population_global2_100m`                                   |
| **Variable**           | `pop_total`                                                          |
| **Units**              | people                                                               |
| **Period**             | Yearly                                                               |
| **Spatial coverage**   | One country: the instance's `extent.country_code`, ingested whole    |
| **Spatial resolution** | ~100 m                                                               |
| **Record start**       | 2015                                                                 |
| **Record end**         | 2030                                                                 |
| **Release**            | `R2025A`                                                             |
| **Source**             | [WorldPop Global2](https://hub.worldpop.org/project/categories?id=3) |
| **Credentials**        | None |

**Coverage** — WorldPop publishes one file per country and year, so the data source needs
`extent.country_code` (ISO 3166-1 alpha-3) in the
[instance configuration](../../operate/instance-guide.md#step-4-configure-the-instance). Each year is
ingested for the whole country, not cropped to the extent's bounding box.

**Sync behaviour** — the dataset template declares the release it reads, `worldpop:R2025A`, and
each ingested dataset records the release it holds. A sync compares the two and, when the
declared release has changed, ingests the years already held again from the new release. While
they match, a sync ingests again only when asked for a later year than the dataset holds (by
default the current year), up to 2030.

**Transforms** — none applied; values are stored as received (population counts per pixel).
