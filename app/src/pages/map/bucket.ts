import { AwsClient } from 'aws4fetch'
import type { Schemas } from '../../api/client'
import { type ByteRange, NotFoundError, type RequestOptions, type Storage, StorageError } from 'icechunk-js'
import { type Collection, fetchJson, type StacAsset } from './catalog'

/** Credentials GeoService issues to read one dataset's folder in the bucket (`GET /datasets/{id}/credentials`). */
type BucketCredentials = Schemas['S3ReadCredentials']

type Signer = { client: AwsClient; base: string; expires: number }

// New credentials are fetched this long before the current ones expire, so no read in flight is refused.
const REFRESH_MARGIN_MS = 60_000

/**
 * The asset's files in the bucket, read with credentials GeoService issues, when its collection
 * offers them (a dataset that needs sign-in, on an instance that issues them); else null, to read
 * it through GeoService.
 */
export function bucketStorage(collection: Collection, asset: StacAsset): Storage | null {
    const href = asset.alternate?.s3?.href
    const credentials = collection.links?.find((link) => link.rel === 'credentials')?.href
    return href?.startsWith('s3://') && credentials ? new SignedBucketStorage(href, credentials) : null
}

/** An Icechunk storage that signs each read of the bucket, fetching new credentials before they expire. */
class SignedBucketStorage implements Storage {
    private current: Signer | null = null
    private pending: Promise<Signer> | null = null

    constructor(
        private readonly href: string,
        private readonly credentialsUrl: string,
    ) {}

    async getObject(path: string, range?: ByteRange, options?: RequestOptions): Promise<Uint8Array> {
        const response = await this.fetch(path, {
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
        return (await this.fetch(path, { method: 'HEAD', signal: options?.signal })).ok
    }

    // Icechunk lists nothing to read a branch.
    // eslint-disable-next-line require-yield
    async *listPrefix(): AsyncIterable<string> {
        throw new StorageError('Listing is not supported on the bucket')
    }

    private async fetch(path: string, init: RequestInit): Promise<Response> {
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
        this.current = { client, base: base.endsWith('/') ? base : `${base}/`, expires: Date.parse(issued.expiration) }
        return this.current
    }
}
