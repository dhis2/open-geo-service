// Reading GeoService's STAC catalog (CLIM-2129): the datasets it lists by kind, and one
// collection with its hrefs made absolute. The catalog is the one any client reads, so this works
// from a copy of it too. No page or map code, so any client of GeoService's catalog can use it.

// The root links one catalog per kind, and a collection's kind is the catalog that lists it.
export const CATALOG_KINDS = { rasters: "raster", vectors: "vector", tables: "table" };

export async function fetchJson(url, init) {
  const res = await fetch(url, init);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

// Every href is resolved against the document it is in: a written catalog names its children and
// files relative to itself.
export function childLinks(document, url) {
  return (document.links ?? [])
    .filter((link) => link.rel === "child" && link.href)
    .map((link) => ({ href: new URL(link.href, url).href, title: link.title }));
}

// `.../<id>/collection.json`: the folder a collection is written in is its dataset id. A STAC
// collection's own `id` also names its kind (`rasters/<id>`).
export function collectionIdFromHref(href) {
  const segments = new URL(href).pathname.split("/").filter(Boolean);
  if (segments.at(-1) === "collection.json") segments.pop();
  return decodeURIComponent(segments.at(-1) ?? "");
}

// Every collection the catalog at *root* lists, as { id, title, href, kind }.
export async function fetchCatalog(root) {
  const catalogs = await Promise.all(
    childLinks(await fetchJson(root), root).map(async (link) => {
      const catalog = await fetchJson(link.href);
      const kind = CATALOG_KINDS[catalog.id];
      if (!kind) return [];
      return childLinks(catalog, link.href).map((child) => {
        const id = collectionIdFromHref(child.href);
        return { id, title: child.title ?? id, href: child.href, kind };
      });
    })
  );
  return catalogs.flat().filter((entry) => entry.id);
}

// A collection with its assets' and links' hrefs made absolute, against the URL it was read from.
export function withAbsoluteHrefs(collection, url) {
  const absolute = (item) => (item?.href ? { ...item, href: new URL(item.href, url).href } : item);
  const assets = Object.fromEntries(
    Object.entries(collection.assets ?? {}).map(([name, asset]) => [name, absolute(asset)])
  );
  return { ...collection, assets, links: (collection.links ?? []).map(absolute) };
}

// Where to read a collection: from the bucket while anyone may read the dataset there
// (`storage.public_url`), so its files, linked relative to it, are read from there too; else from
// GeoService, at *href*. The dataset's `stac` link says which: it is absolute only when it names
// the bucket. *service* is GeoService's address, such as `https://example.org/geoservice`.
async function collectionUrl(service, datasetId, href) {
  try {
    const res = await fetch(`${service}/datasets/${encodeURIComponent(datasetId)}`, {
      headers: { Accept: "application/json" },
    });
    if (!res.ok) return href;
    const link = ((await res.json()).links ?? []).find((link) => link.rel === "stac");
    return link && URL.canParse(link.href) ? link.href : href;
  } catch {
    return href;
  }
}

// The collection with absolute hrefs, read from the bucket when the dataset is public there, else
// from GeoService. A bucket that refuses falls back to GeoService: on AWS a new public grant takes
// about five minutes to apply (instance guide).
export async function fetchCollection(service, datasetId, href) {
  const url = await collectionUrl(service, datasetId, href);
  if (url !== href) {
    try {
      const res = await fetch(url);
      if (res.ok) return withAbsoluteHrefs(await res.json(), url);
    } catch {}
  }
  return withAbsoluteHrefs(await fetchJson(href), href);
}
