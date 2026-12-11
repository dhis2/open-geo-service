# S3 requests, time and cost of a daily sync

Measured on 9 December 2026. Not published on the documentation site.

## Set-up

- CHIRPS3 daily over an Africa extent: 1460 x 1440 cells at 0.05°, a two-level pyramid
  (16 chunks a day at level 0, 2 at level 1).
- 60 days ingested, then five one-day syncs.
- An AWS S3 bucket in `eu-west-2`, with a proxy in front that logs every request.
- Run from a t3.medium in `eu-west-2` and from a laptop in Norway.
- Code: main at 1e69f234, and the branch of PR #687, which merges a raster's statistics from a
  summary of each period instead of reading sampled periods back.

## One-day sync

| | main, in region | main, laptop | #687, laptop |
| --- | --- | --- | --- |
| Requests | 954-1,010 | 954-1,010 | 514-574 |
| PUT | 56 | 56 | 58 |
| Chunk GETs | 510 | 510 | 64 |
| Read | 59 MB | 59 MB | 4.8 MB |
| Written | 2.7 MB | 2.7 MB | 2.7 MB |
| Time in the bucket | 21-23 s | 32-34 s | 24-72 s |
| Wall time | 50-61 s | 57-73 s | 51-110 s |

- The same code makes the same requests in and out of the region. The region changes only the
  time, about 10 s a sync.
- On main, the 510 chunk GETs are the statistics sample: 32 periods of 16 level-0 chunks.
- Manifest, refs and snapshot GETs grow by about 14 a sync on both branches, as every append
  adds manifests and every open of the store reads them. PR #686 removes these reads.
- The rest of a sync is the fetch from the data source (10-35 s, depending on the connection)
  and the processing.

## 60-day ingest

| | In region | Laptop |
| --- | --- | --- |
| Requests | 5,118 | 5,119 |
| PUT | 2,510 | 2,511 |
| Written | 242 MB | 242 MB |
| Time in the bucket | 107 s | 162 s |
| Wall time | 173 s | 201 s |

## Cost

At AWS `eu-west-2` prices (about $0.0053 per 1,000 PUT or LIST requests, $0.00042 per 1,000
GETs, $0.024 per GB-month and $0.09 per GB sent out of AWS), for an instance with 10 daily
datasets syncing once a day, with #687:

- Sync requests: about $0.20 a month.
- Writer lease, renewed every 20 s: about 130,000 PUTs, $0.70 a month.
- Storage: about 1 GB a year for each daily dataset at this extent.
- Egress for a writer outside AWS: about 5 MB a sync, 1.5 GB and $0.15 a month. In region, none.
- Readers: $0.09 for every GB sent to a client, usually the largest cost.

Both egress charges apply only once the account has used the first 100 GB a month that AWS
sends to the internet free, a single allowance shared by all its services and regions. A small
instance with no other egress pays nothing for either.
