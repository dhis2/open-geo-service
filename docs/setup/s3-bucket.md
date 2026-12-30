# Run on an S3 bucket

This page is for operators who keep an instance's `catalog/` in an S3-compatible bucket rather
than on the writer's disk. The `storage` block that sets it up, and what moves to the bucket, are
in [Data folder layout](../reference/data-folder-layout.md#in-an-s3-bucket).

With `catalog/` in a bucket, the instance is two parts: the bucket, and the writer with its
`data_dir`.

## Where the writer runs

One virtual machine with a persistent block volume for `data_dir`,
running the same Docker image as on a laptop: EC2 with EBS, or the same on a country's own
infrastructure. On Kubernetes, a StatefulSet with one replica and a persistent volume.

- **One long-running process.** It holds the writer lease, runs the scheduler and ingests that
  take minutes to hours, so serverless functions do not fit.
- **A local disk for `data_dir`.** It holds the records, job state, the download cache and
  `tmp/`. Network file storage such as EFS is not suitable.
- **It serves the reads as well.** `catalog/` holds datasets that are not published, so the
  bucket stays private and every read goes through Open Geo Service, which reads from the bucket,
  unless public reads or reader credentials are on (below). Readers on other machines have no
  records to serve from yet. Size the machine and its outgoing traffic for the readers.
- **Time to stop.** A stopping writer releases the lease only after its open requests have
  finished, which can take longer than the 10 s Docker waits by default (30 s on Kubernetes)
  before it kills the process. Set `stop_grace_period: 60s` on the service in the compose
  file, or `terminationGracePeriodSeconds: 60` on Kubernetes. A writer killed before the
  release leaves the lease unreleased, so the next start needs
  `GEOSERVICE_TAKE_OVER_WRITER_LEASE=1`. A `POST /ingestions` sent without
  `Prefer: respond-async` answers only when the ingest ends, and the stop waits for it.

## The writer lease in the bucket

Besides the lock on `writer.lock` in its data folder ([One writer per instance](instance-guide.md#one-writer-per-instance)), the
writer holds a lease in the bucket, so writers on other machines with data folders of their
own see it:

- **The lease is `writer.json` under the bucket prefix**, beside `catalog/`. The writer renews it
  every 20 s, each time with a write the bucket accepts only if the lease is still the one it
  last wrote.
- **A second writer stops at once** with an error naming the holder.
- **The lease hands on the records.** The writer rewrites `catalog/` from the records in its own
  `data_dir`, so a writer with an empty or older `data_dir` would remove published datasets from
  the catalog. A writer that stops, as with `docker stop` or Ctrl-C, or a script that ends,
  refuses further writes, waits for a record write in flight, and releases the lease with a
  digest of its records. The next writer starts only with the same records, or on a prefix with
  no catalog yet; the takeover setting below does not change that.
- **A lease that was never released is taken over only when asked**, as after a crash or a
  killed process. Once the old writer has stopped and its `data_dir` is in place, start the new
  one once with `GEOSERVICE_TAKE_OVER_WRITER_LEASE=1`. The bucket cannot tell whether the old
  writer has stopped, or whether a write it sent has landed, so nothing takes it over unattended.
- **A writer that could not renew for 50 s stops writing**, as a laptop that slept or a frozen
  process, since another may have taken the lease meanwhile. Every write checks first: a commit,
  a branch move, a record and every file. A writer that stops waits up to 5 s for its file
  writes in flight before it releases the lease, and leaves it unreleased if they have not
  finished. A crash or a lost lease between the check and the write is not covered. A raster
  commit is still refused there by Icechunk if the other writer moved the branch; a file write
  is not.
- **To roll the catalog back to an older `data_dir` on purpose**, stop the writer, delete
  `writer.json` beside `catalog/` in the bucket, then start the writer with the older `data_dir`
  and `GEOSERVICE_TAKE_OVER_WRITER_LEASE=1`.

## Public reads

With `public_reads: true` in the `storage` block, clients read published,
unrestricted datasets straight from the bucket ([In an S3 bucket](../reference/data-folder-layout.md#in-an-s3-bucket)).

- Set `public_url` to where clients read `catalog/` from, and the API sends them there:
  `https://<bucket>.s3.<region>.amazonaws.com/<prefix>/catalog` on AWS, or a CDN's address. It
  has to be reachable from clients, so not an endpoint on the server's own network. Browser
  clients, such as the map viewer, also need the bucket's CORS to allow their origin (below).
- The writer's credentials need `s3:GetBucketPolicy`, `s3:PutBucketPolicy` and
  `s3:DeleteBucketPolicy` on the bucket. On AWS, turn off Block Public Access's
  `BlockPublicPolicy` and `RestrictPublicBuckets` for the bucket, or the policy is refused.
- The writer adds one statement, its Sid starting with `GeoServicePublicReads`, and keeps the
  bucket's other statements. To turn public reads off, set `public_reads: false` and remove
  that statement: the writer does not touch the policy without the setting.
- Give each instance with public reads a bucket of its own. S3 replaces a bucket policy whole, so
  two instances under different prefixes of one bucket can overwrite each other's statement, and
  bring back a read the other has just closed.
- An AWS bucket policy holds at most 20 KB, enough for a few hundred published datasets. Past
  that the statement is removed and every read goes through Open Geo Service; the writer logs it.
- If the writer can neither write the policy nor remove its statement, for example after its
  credentials lost the policy permissions, the bucket may still let anyone read a dataset
  restricted since. Restricting a dataset then answers 503, the writer does not start, and a
  running writer keeps trying.
- AWS takes about five minutes to apply a change to who may read a file, and answers anonymous
  reads of it both ways meanwhile, more of them the new way as the minutes pass. So for about five
  minutes after a dataset is published some reads of it are refused, and after it is restricted,
  or its statement removed, some are still answered. Files whose access does not change, such as
  the other published datasets, are not affected. The policy changes only when a dataset is
  published or its readers change, not on a sync. Restrict a dataset at least five minutes before
  its data must be private, and restrict data that may have to close at short notice before its
  first publication, so it is never public. Let a client retry a 403 on a dataset published in
  the last few minutes.
- A published raster's folder includes its store's write branch, so its unpublished commits are
  readable by naming that branch.
- RustFS, which the tests run against, and AWS S3 have bucket policies. Cloudflare R2 and Google
  Cloud Storage's S3 interface have none: keep `public_reads` off there.

## Reads of what needs sign-in

With `read_role` in the `storage` block, readers of a dataset
that needs sign-in, a restricted dataset or any on an instance that requires sign-in for reads,
read it from the bucket with temporary credentials Open Geo Service issues them for its folder
([In an S3 bucket](../reference/data-folder-layout.md#in-an-s3-bucket)). GDAL and boto3 take the credential
as below; Open Geo Service's own clients, the Python client and the map viewer, still read through
Open Geo Service. Turn on public reads as well, for the datasets anyone may read: credentials are
issued only for what needs sign-in.

- On AWS, create a role for the readers, which the writer assumes and narrows to one dataset's
  folder for each credential. Its permissions are the most any credential gets: reading
  `catalog/` under the prefix.

  ```json
  {
    "Version": "2012-10-17",
    "Statement": [
      { "Effect": "Allow", "Action": "s3:GetObject", "Resource": "arn:aws:s3:::<bucket>/<prefix>/catalog/*" },
      {
        "Effect": "Allow",
        "Action": "s3:ListBucket",
        "Resource": "arn:aws:s3:::<bucket>",
        "Condition": { "StringLike": { "s3:prefix": "<prefix>/catalog/*" } }
      }
    ]
  }
  ```

  Its trust policy lets the writer's IAM user or role assume it, and the writer's own policy
  allows `sts:AssumeRole` on it:

  ```json
  {
    "Version": "2012-10-17",
    "Statement": [
      { "Effect": "Allow", "Principal": { "AWS": "<the writer's user or role ARN>" }, "Action": "sts:AssumeRole" }
    ]
  }
  ```

  Set `read_role` to the role's ARN, and `region`, as readers sign for it. A credential can do
  no more than the role, so if it reads nothing, not even its own dataset's folder, the role's
  policy does not cover the instance's `prefix`.
- MinIO and RustFS issue the same credentials from the bucket's endpoint, for any `read_role`;
  the writer's own permissions are their ceiling there. Readers reach the bucket at `endpoint`
  too, so when the writer uses an address on the server's own network (`http://minio:9000`),
  set `read_endpoint` to the one browsers and notebooks reach, such as `https://s3.example.org`.
- Only published datasets get credentials, as only they have a collection that links to them.
- A credential lasts 30 minutes, so a reader removed from a dataset can read it until theirs
  expires. A raster's folder includes its store's write branch, so a reader can also read its
  unpublished commits.
- boto3 and GDAL (3.12 and later) fetch the credential themselves, and renew it, as container
  credentials: set `AWS_CONTAINER_CREDENTIALS_FULL_URI` to the dataset's
  `https://<instance>/datasets/<id>/credentials` and `AWS_CONTAINER_AUTHORIZATION_TOKEN` to
  `Bearer <token>`, with `AWS_REGION`, and on MinIO or RustFS `AWS_S3_ENDPOINT` (GDAL) or
  `AWS_ENDPOINT_URL_S3` (boto3) and, in GDAL, `AWS_VIRTUAL_HOSTING=FALSE`. They accept that URL
  over HTTPS, or HTTP on `localhost`. GDAL keeps one credential for the whole process, so read
  one such dataset per process. Then read the file's `alternate.s3` address in the
  collection (`/vsis3/` in GDAL); the collection's `storage:schemes` says where the bucket is. Other
  clients read the dataset through Open Geo Service, which needs no credential.

## Browser clients

A web page reads the bucket only if the bucket's CORS allows the page's
origin: the map viewer at the instance's own address, DHIS2's Maps app at the DHIS2 instance's,
GeoLibre on the web, and [Portolan Browser](https://browser.portolan-sdi.org/), which a dataset's
page links to. Without it the browser refuses every read, and RustFS, like AWS S3, sends
no CORS headers until a rule is set. Readers fetch parts of files, so the rule allows the `Range`
header and exposes `Content-Range` and `ETag`:

```json
{
  "CORSRules": [
    {
      "AllowedOrigins": [
        "https://geoservice.example.org",
        "https://dhis2.example.org",
        "https://browser.portolan-sdi.org"
      ],
      "AllowedMethods": ["GET", "HEAD"],
      "AllowedHeaders": ["*"],
      "ExposeHeaders": ["Content-Range", "Content-Length", "ETag"],
      "MaxAgeSeconds": 3600
    }
  ]
}
```

Set it with `aws s3api put-bucket-cors --bucket <bucket> --cors-configuration file://cors.json`,
adding `--endpoint-url` for a bucket outside AWS. Clients outside a browser (GDAL, Python,
QGIS) need no CORS.

## A CDN in front

The bucket's owner pays for what clients read from it, so a busy instance can
put a CDN in front and set `public_url` to the CDN's address. Three rules keep it correct:

- **Read the bucket as anyone does.** Point the CDN at the bucket's public address, without
  credentials of its own (on CloudFront, no origin access control). The bucket policy then
  decides what the CDN can serve. A CDN with its own access to the bucket would serve unpublished
  and restricted datasets too.
- **Keep what the bucket says, and nothing it does not.** Open Geo Service stores each file it writes
  with a `Cache-Control` header: revalidate for the catalog's documents and data files. Icechunk
  stores its objects with none, and its `repo` file, which says where each branch is, changes with
  every commit. So the CDN follows the object's `Cache-Control` and caches an object without one
  for no time at all. A CDN that caches it for its default time, often a day, serves a dataset
  as it was a day earlier. A CDN that sends CORS headers itself, or passes on the bucket's, needs
  the `Origin` header in its cache key. Do not cache the bucket's 403 answers either (on
  CloudFront, an error caching minimum TTL of 0 for 403, which is 10 s by default): the bucket
  refuses some reads of a dataset in the minutes after its publication, and a cached refusal
  makes that last.
- **Keep Icechunk's write-once objects for good.** Files in an Icechunk store's `chunks/`,
  `manifests/`, `snapshots/` and `transactions/` folders are named by their content's id and never
  rewritten, so a path rule such as `*.icechunk/chunks/*` can cache them for a year, as `/stac`
  does.

A cached object outlives a change to the policy. Restricting a dataset stops new reads from the
bucket within about five minutes, but the CDN serves what it has kept until it expires, which
for Icechunk's write-once objects is a year. When restricting a published dataset, also clear
the CDN's copy of its folder once those five minutes have passed: `rasters/`, `vectors/` or
`tables/` and its id below the CDN's address, for example
`aws cloudfront create-invalidation --distribution-id <id> --paths "/rasters/<dataset_id>/*"`.

## Backups

The bucket holds the data and `catalog/`; `data_dir` holds the records that say what
is in it. Back up the writer's volume with the platform's snapshots (EBS snapshots, a provider's
volume backups, a Kubernetes VolumeSnapshot). `cache/` and `tmp/` can be left out; everything
else in `data_dir` is needed. To copy the state database on its own, use SQLite's backup, not a
file copy ([The state database](../reference/data-folder-layout.md#the-state-database)). Also copy the dataset restrictions somewhere outside the volume
whenever they change, as a snapshot's copy may grant a reader removed since:
`python -m open_geo_service.restrictions export restrictions.json` writes them to a file, and
runs beside the writer.

The bucket holds the only copy of the data, so turn on its versioning too (S3 Versioning, with a
lifecycle rule that expires noncurrent versions after a few weeks), or the provider's object
backups. A version overwritten or removed by mistake, or by a restore, can then be recovered.

## Restoring

After the writer's volume is lost, from the bucket and the latest snapshot:

1. Put the snapshot's `data_dir` on the new writer's volume.
2. Put back the dataset restrictions as they were when the writer was lost, before it starts.
   They are in the state database in `data_dir` ([Private data](../security/restricting-data-access.md#private-data)),
   and the snapshot's copy is as old as the snapshot: a reader removed since would read again,
   and a dataset restricted since would be served to everyone. Replace them with the copy kept
   outside the volume (see [Backups](#backups)): `python -m open_geo_service.restrictions restore
   restrictions.json`. Without a current copy, restrict every dataset to
   operators: write a file with an entry for each dataset folder under the bucket's
   `catalog/<kind>/`, `"<dataset id>": {"mode": "restricted", "readers": []}`, and restore it.
   Keep the writer off public traffic until each dataset is set again with
   `PUT /datasets/{id}/access`: its readers, or `{"mode": "unrestricted"}` for a public one.
3. Copy `catalog/vectors/` and `catalog/tables/` under the bucket's prefix to another prefix,
   or note the time to find their bucket versions by. The writer can write before step 5: it
   recovers jobs at startup, and a schedule or a pipeline delivery can write to a table. A
   table fed by a pipeline has no provider to fetch it from again. Open Geo Service 0.2.0 and
   earlier named a table's files by their rows' time, not by when they were written, so a late
   delivery's file can sort before the one it replaced, and the refusal in step 6 misses it.
   Before step 4, check every table dataset whose folder holds a Parquet file besides the one
   its record names, as step 6 describes, and choose the file to keep by its rows or its
   modification time, not by its name.
4. Start the writer once with `GEOSERVICE_TAKE_OVER_WRITER_LEASE=1`. The lease in the bucket is
   the lost writer's, so it is refused without the setting. If the lost writer had stopped
   cleanly, its lease holds a digest of its newer records, which the setting never overrides:
   delete `writer.json` under the bucket's prefix first, the deliberate choice to start from
   the snapshot's records.
5. Fetch again every vector dataset updated after the snapshot, and every table dataset once
   step 6 has brought its newest file back under its recorded name. A record that names a
   removed file is left out of the listings and the catalog until then. Raster records are
   brought into step with their stores at startup. A start with the takeover setting keeps the
   newer files no restored record names, the only copy of data the provider may no longer
   serve; restart without the setting only after the fetches, as that start removes them.
6. A table dataset whose restored record does not name the newest Parquet file in its folder
   refuses every write, its fetch and its pipeline's deliveries: the recorded file was removed,
   or is still there but older. The refusal names the files. Each write merges into the file
   before it, so the newest holds the table's values as of the loss, but it may be from a write
   the lost writer had not finished recording, which no caller was told had succeeded. Keep it
   to keep that write's rows, or keep the one before it to leave them out: move the file you
   keep to the recorded name and remove every newer one; the next write merges into it. Then
   check its periods (`GET /tables/{id}/rows`) against the copy before the restore counts as
   done, and keep the copy until every table is whole.

## Providers

The writer lease needs a bucket that refuses a create-only write when the object
exists and a write whose ETag no longer matches. These passed the S3 tests:

| Provider | Version or region | Endpoint |
| -------- | ----------------- | -------- |
| RustFS | 1.0.7 (CI) | self-hosted |
| AWS S3 | `eu-west-2` | none (the default) |

## For contributors: testing a provider

To check that another provider works, create an empty bucket with a rule that expires objects after a
day, as the tests leave their prefixes behind. Set these in `.env`, then run
`make test-s3-hosted`:

```bash
GEOSERVICE_TEST_S3_BUCKET=
GEOSERVICE_TEST_S3_ENDPOINT=          # empty for AWS S3
GEOSERVICE_TEST_S3_REGION=
GEOSERVICE_TEST_S3_ACCESS_KEY_ID=
GEOSERVICE_TEST_S3_SECRET_ACCESS_KEY=
GEOSERVICE_TEST_S3_READ_ROLE=         # optional: a role for reader credentials, as above
```
