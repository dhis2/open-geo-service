import { AwsClient } from 'aws4fetch'
import { type ByteRange, NotFoundError, type RequestOptions, type Storage, StorageError } from 'icechunk-js'
import { PMTiles, type Protocol, type RangeResponse, type Source } from 'pmtiles'
import type { Schemas } from '../../api/client'
import { type Collection, fetchJson, type StacAsset } from './catalog'

/** Credentials GeoService issues to read one dataset's folder in the bucket (`GET /datasets/{id}/credentials`). */
type BucketCredentials = Schemas['S3ReadCredentials']

type Signer = { client: AwsClient; base: string; expires: number }

// New credentials are fetched this long before the current ones expire, so no read in flight is refused.
const REFRESH_MARGIN_MS = 60_000

/**
 * The asset's file or folder in the bucket, read with credentials GeoService issues, when its
 * collection offers them (a dataset that needs sign-in, on an instance that issues them); else
 * null, to read it through GeoService.
 */
function bucketReader(collection: Collection, asset: StacAsset): BucketReader | null {
    const href = asset.alternate?.s3?.href
    const credentials = collection.links?.find((link) => link.rel === 'credentials')?.href
    return href?.startsWith('s3://') && credentials ? new BucketReader(href, credentials) : null
}

/** A raster's Icechunk repository in the bucket, or null to read it through GeoService (`bucketReader`). */
export function bucketStorage(collection: Collection, asset: StacAsset): Storage | null {
    const reader = bucketReader(collection, asset)
    return reader ? new SignedBucketStorage(reader) : null
}

/**
 * A feature collection's tiles in the bucket, as the `pmtiles://` URL *protocol* reads them, or
 * null to read them through GeoService (`bucketReader`).
 */
export function bucketTiles(protocol: Protocol, collection: Collection, asset: StacAsset): string | null {
    const reader = bucketReader(collection, asset)
    if (!reader) {
        return null
    }
    if (!protocol.get(reader.href)) {
        protocol.add(new PMTiles(new SignedSource(reader)))
    }
    return `pmtiles://${reader.href}`
}

/** A whole file in the bucket, such as a table's Parquet file, or null to read it through GeoService (`bucketReader`). */
export function bucketFile(collection: Collection, asset: StacAsset): (() => Promise<ArrayBuffer>) | null {
    const reader = bucketReader(collection, asset)
    if (!reader) {
        return null
    }
    return async () => {
        const response = await reader.fetch('', {})
        if (!response.ok) {
            throw new Error(`HTTP ${response.status} reading the file from the bucket`)
        }
        return response.arrayBuffer()
    }
}

/** Signed reads of one file or folder in the bucket, with new credentials fetched before they expire. */
class BucketReader {
    private current: Signer | null = null
    private pending: Promise<Signer> | null = null

    constructor(
        readonly href: string,
        private readonly credentialsUrl: string,
    ) {}

    /** A signed request for *path* below the folder, or for the file itself with none. */
    async fetch(path: string, init: RequestInit): Promise<Response> {
        const { client, base } = await this.signer()
        return client.fetch(`${base}${path.replace(/^\//, '')}`, init)
    }

    private signer(): Promise<Signer> {
        if (this.current && this.current.expires - REFRESH_MARGIN_MS > Date.now()) {
            return Promise.resolve(this.current)
        }
        this.pending ??= this.issue().finally(() => {
            this.pending = null
        })
        return this.pending
    }

    private async issue(): Promise<Signer> {
        const issued = await fetchJson<BucketCredentials>(this.credentialsUrl)
        const folder = `s3://${issued.bucket}/${issued.prefix}`
        if (!this.href.startsWith(folder)) {
            throw new StorageError(`The credentials read ${folder}, not ${this.href}`)
        }
        const client = new AwsClient({
            accessKeyId: issued.access_key_id,
            secretAccessKey: issued.secret_access_key,
            sessionToken: issued.session_token,
            service: 's3',
            // A bucket outside AWS has no region in its address, and most sign for this one.
            region: issued.region ?? 'us-east-1',
        })
        const base = `${issued.url}${this.href.slice(folder.length)}`
        this.current = { client, base, expires: Date.parse(issued.expiration) }
        return this.current
    }
}

/** An Icechunk storage that signs each read of the repository's folder in the bucket. */
class SignedBucketStorage implements Storage {
    constructor(private readonly reader: BucketReader) {}

    async getObject(path: string, range?: ByteRange, options?: RequestOptions): Promise<Uint8Array> {
        const response = await this.reader.fetch(path, {
            headers: range ? { Range: `bytes=${range.start}-${range.end - 1}` } : {},
            signal: options?.signal,
            cache: options?.cache,
        })
        if (response.status === 404) {
            throw new NotFoundError(path)
        }
        if (response.status !== 200 && response.status !== 206) {
            throw new StorageError(
                `HTTP ${response.status} reading ${path} from the bucket`,
                undefined,
                response.status,
            )
        }
        const body = new Uint8Array(await response.arrayBuffer())
        // A server may answer a range with the whole object.
        return range && response.status === 200 ? body.slice(range.start, range.end) : body
    }

    async exists(path: string, options?: RequestOptions): Promise<boolean> {
        return (await this.reader.fetch(path, { method: 'HEAD', signal: options?.signal })).ok
    }

    // Icechunk lists nothing to read a branch.
    // eslint-disable-next-line require-yield
    async *listPrefix(): AsyncIterable<string> {
        throw new StorageError('Listing is not supported on the bucket')
    }
}

/** A PMTiles archive in the bucket, each range read signed. */
class SignedSource implements Source {
    constructor(private readonly reader: BucketReader) {}

    getKey(): string {
        return this.reader.href
    }

    async getBytes(offset: number, length: number, signal?: AbortSignal): Promise<RangeResponse> {
        const response = await this.reader.fetch('', {
            headers: { Range: `bytes=${offset}-${offset + length - 1}` },
            signal,
        })
        if (response.status !== 200 && response.status !== 206) {
            throw new Error(`HTTP ${response.status} reading the tiles from the bucket`)
        }
        const data = await response.arrayBuffer()
        return {
            // A server may answer a range with the whole object.
            data: response.status === 200 ? data.slice(offset, offset + length) : data,
            etag: response.headers.get('etag') ?? undefined,
        }
    }
}
