// The catalog walk the map viewer starts from, against a catalog written with relative hrefs.
import assert from "node:assert/strict";
import { test } from "node:test";

import { fetchCatalog, fetchCollection } from "../../open_geo_service/static/map/catalog.js";

const BASE = "https://example.org/geoservice";

function serve(documents) {
  globalThis.fetch = async (url) => {
    const body = documents[String(url)];
    return body === undefined
      ? { ok: false, status: 404, json: async () => ({}) }
      : { ok: true, status: 200, json: async () => body };
  };
}

test("lists every collection by the kind catalog that links it, and skips other catalogs", async () => {
  serve({
    [`${BASE}/stac/catalog.json`]: {
      links: [
        { rel: "child", href: "./rasters/catalog.json" },
        { rel: "child", href: "./tables/catalog.json" },
        { rel: "child", href: "./other/catalog.json" },
        { rel: "self", href: "./catalog.json" },
      ],
    },
    [`${BASE}/stac/rasters/catalog.json`]: {
      id: "rasters",
      links: [{ rel: "child", href: "./chirps%20daily/collection.json", title: "CHIRPS daily" }],
    },
    [`${BASE}/stac/tables/catalog.json`]: {
      id: "tables",
      links: [{ rel: "child", href: "./rain_by_district/collection.json" }],
    },
    [`${BASE}/stac/other/catalog.json`]: { id: "other", links: [{ rel: "child", href: "./x/collection.json" }] },
  });

  assert.deepEqual(await fetchCatalog(`${BASE}/stac/catalog.json`), [
    {
      id: "chirps daily",
      title: "CHIRPS daily",
      href: `${BASE}/stac/rasters/chirps%20daily/collection.json`,
      kind: "raster",
    },
    {
      id: "rain_by_district",
      title: "rain_by_district",
      href: `${BASE}/stac/tables/rain_by_district/collection.json`,
      kind: "table",
    },
  ]);
});

test("reads a collection from the bucket while it is public there, and from GeoService when the bucket refuses", async () => {
  const href = `${BASE}/stac/vectors/districts/collection.json`;
  const bucket = "https://bucket.example.org/catalog/vectors/districts/collection.json";
  const collection = { assets: { tiles: { href: "./districts.pmtiles" } }, links: [] };
  serve({
    [`${BASE}/datasets/districts`]: { links: [{ rel: "stac", href: bucket }] },
    [bucket]: collection,
    [href]: collection,
  });
  const fromBucket = await fetchCollection(BASE, "districts", href);
  assert.equal(fromBucket.assets.tiles.href, "https://bucket.example.org/catalog/vectors/districts/districts.pmtiles");

  serve({ [`${BASE}/datasets/districts`]: { links: [{ rel: "stac", href: bucket }] }, [href]: collection });
  const fromService = await fetchCollection(BASE, "districts", href);
  assert.equal(fromService.assets.tiles.href, `${BASE}/stac/vectors/districts/districts.pmtiles`);
});
