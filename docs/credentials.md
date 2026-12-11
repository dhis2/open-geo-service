# Data source credentials

Some built-in data sources read from providers that need a free account and a key. Only the data sources you ingest need theirs: CHIRPS v3, WorldPop and Overture Maps need none. Listing data sources needs no keys; a missing key is reported when an ingestion or sync opens its source.

## Which data sources need which key

| Data sources | Key |
| --- | --- |
| [ERA5-Land](era5_land_datasets.md) monthly (`era5land_*_monthly`), their monthly normals and anomalies | [`EDH_API_KEY`](#edh) |
| ERA5-Land daily normals (`era5land_*_daily_normal_1991_2020`) | [`EDH_API_KEY`](#edh) |
| [Copernicus DEM](built_in_datasets.md#copernicus-elevation-static) (`copdem30_elevation_static`, `copdem90_elevation_static`) | [`EDH_API_KEY`](#edh) |
| [ERA5-Land](era5_land_datasets.md) daily (`era5land_*_daily`, `_daily_min`, `_daily_max`) | [`CDS_API_KEY`](#cds) |
| [ERA5-Heat](built_in_datasets.md#era5-heat-thermal-comfort-index-utci-daily) (`era5heat_utci_daily*`) | [`CDS_API_KEY`](#cds) |
| [ESA CCI land cover](built_in_datasets.md#esa-cci-c3s-land-cover-class-yearly) (`esacci_landcover_class_yearly`) | [`CDS_API_KEY`](#cds) |
| ERA5-Land daily anomalies (`era5land_*_daily_anomaly_1991_2020`, `_daily_relative_anomaly_1991_2020`) | [`EDH_API_KEY`](#edh) and [`CDS_API_KEY`](#cds): they combine a daily dataset with a daily normal |
| [CLMS NDVI](built_in_datasets.md#copernicus-clms-vegetation-index-ndvi-v3-dekadal) (`clms_ndvi_v3_dekadal`) | [`CDSE_S3_ACCESS_KEY` and `CDSE_S3_SECRET_KEY`](#cdse) |

## Where the keys go

Open Geo Service reads the keys from environment variables:

```bash
EDH_API_KEY=<your-earth-data-hub-personal-access-token>
CDS_API_KEY=<your-cds-api-key>
CDSE_S3_ACCESS_KEY=<your-cdse-s3-access-key>
CDSE_S3_SECRET_KEY=<your-cdse-s3-secret-key>
```

Set them however your deployment sets environment variables: in the shell or service manager, in your container platform's settings or secrets, or in a `.env` file in the directory Open Geo Service starts from. A `.env` file is read at startup and does not override a variable that is already set. Both `compose.yml` and `compose.ghcr.yml` pass `.env` to the container with `env_file`. Restart Open Geo Service after changing a key: it reads the variables when it starts.

**Set up before this release?** Open Geo Service no longer reads `~/.netrc` or `~/.ecmwfdatastoresrc`; set both keys as environment variables. The ERA5-Land daily datasets read from CDS, so they need the CDS key even where they once needed only Earth Data Hub.

## Earth Data Hub {#edh}

[Earth Data Hub](https://earthdatahub.destine.eu) is part of the Destination Earth (DestinE) Platform.

1. Create a free account on the [DestinE Platform](https://platform.destine.eu) and sign in to [earthdatahub.destine.eu](https://earthdatahub.destine.eu).
2. Open the user menu (**Welcome**, top right) → **Quota & API keys**, and copy the default token under [My personal access tokens](https://earthdatahub.destine.eu/quota-api-keys#my-personal-access-tokens).
3. Set it as the `EDH_API_KEY` environment variable.

!!! warning "Use an Earth Data Hub token, not a DestinE Platform key"
    The DestinE Platform and Earth Data Hub both issue keys. A key created on the DestinE Platform, under **Welcome → Account Settings → API Keys**, is refused by the data stores Open Geo Service reads (`data.earthdatahub.destine.eu`) with HTTP 426. Use the personal access token from **Quota & API keys** on Earth Data Hub; it starts with `edh_pat_`.

Each user may make 500,000 requests a month, counted per chunk read; **Quota & API keys** shows how many are used. A large extent or a long time range uses more. When they are used up, Earth Data Hub refuses every request with HTTP 429 until the quota resets on the first of the month.

Some Earth Data Hub datasets, such as Climate DT, also need upgraded access to the DestinE Platform, which is reviewed before it is granted. Without it, Earth Data Hub accepts the key but refuses the dataset with HTTP 403.

## Copernicus Climate Data Store {#cds}

1. Register at the [Copernicus Climate Data Store](https://cds.climate.copernicus.eu) (CDS).
2. Copy the API key from your [CDS profile](https://cds.climate.copernicus.eu/profile).
3. Set it as the `CDS_API_KEY` environment variable.
4. Accept the licence of each dataset you ingest: sign in, open its CDS page, and accept the licence under **Terms of use** at the bottom of the **Download** tab.

    | Data sources | CDS dataset |
    | --- | --- |
    | ERA5-Land daily | [reanalysis-era5-land](https://cds.climate.copernicus.eu/datasets/reanalysis-era5-land?tab=download) |
    | ERA5-Heat | [derived-utci-historical](https://cds.climate.copernicus.eu/datasets/derived-utci-historical?tab=download) |
    | ESA CCI land cover | [satellite-land-cover](https://cds.climate.copernicus.eu/datasets/satellite-land-cover?tab=download) |

Without the licence the key is valid but every read of that dataset is refused with HTTP 403. Your CDS profile lists the licences you have accepted.

## Copernicus Data Space Ecosystem S3 {#cdse}

1. Create a free account at the [Copernicus Data Space Ecosystem](https://dataspace.copernicus.eu/) (CDSE).
2. Create a key pair in the [CDSE S3 key manager](https://eodata-s3keysmanager.dataspace.copernicus.eu/). Choose a distant expiry date: the keys stop working on that date.
3. Copy both keys at once: the secret key is shown only once.
4. Set them as the `CDSE_S3_ACCESS_KEY` and `CDSE_S3_SECRET_KEY` environment variables.

These are S3 keys, not the OAuth client credentials CDSE also issues. When they expire, create a new pair the same way and replace both values.

## Troubleshooting {#troubleshooting}

The ingestion or sync job reports the error, and for the refusals below says what to fix. What each one means:

| Error | Cause | Fix |
| --- | --- | --- |
| `EDH_API_KEY is not set` (or another variable) | The environment variable is missing or empty, or the server was not restarted after adding it | Set it and restart |
| HTTP 401 | The key is wrong or was revoked | Copy the key again from the provider |
| Earth Data Hub, HTTP 426 | A DestinE Platform key instead of an Earth Data Hub token | Use the token from [Quota & API keys](#edh) |
| Earth Data Hub, HTTP 403 | The key is valid, but the dataset needs upgraded DestinE access | Request upgraded access on the DestinE Platform |
| Earth Data Hub, HTTP 429 | The monthly quota of 500,000 requests is used up | Wait until the first of the month |
| CDS, HTTP 403 | The dataset's licence is not accepted | Accept it on the dataset's CDS page, see [above](#cds) |
| CDSE S3, HTTP 403, `AccessDenied` or `InvalidAccessKeyId` | The S3 keys have expired or are wrong | Create a new pair in the [key manager](#cdse) |
| `The data provider … answered 5xx …` | The provider is down or overloaded | Try again later |

For other errors the message gives the provider's host and status, but often not its explanation. To see the provider's full answer, request a store's metadata with your key; for Earth Data Hub:

```bash
curl -si -u "edh:$EDH_API_KEY" https://data.earthdatahub.destine.eu/era5/era5-land-daily-utc-v1.zarr/zarr.json | head -30
```

A `200` with a JSON document means the key works; any other status, and the body under it, is the provider's reason.
