#!/usr/bin/env bash
# Build the openEO Web Editor that GeoService serves at /openeo, into the package.
#
# `make build-openeo-editor` runs it, as the Docker image and the release do; the output is not
# kept in git. It needs git and Node.js 22 or later. The build adds GeoService's settings and
# colours through the editor's own config.js and theme.scss, and instance.js, geoservice.css and
# geoservice.js to its index.html; its components are not changed. To upgrade the editor, change
# VERSION and COMMIT together (`git ls-remote <REPO> refs/tags/<VERSION>`) and check /openeo.
set -euo pipefail

VERSION=v0.16.0
COMMIT=67f7ac4d69674cf51e825b887ed56da96a15a1fa
REPO=https://github.com/Open-EO/openeo-web-editor.git

here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/.." && pwd)"
out="$root/open_geo_service/openeo/editor"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

# The commit itself, so a moved tag cannot change what is built. Its own build step still fetches
# the spectral indices list from awesome-spectral-indices, which is not pinned.
git init --quiet "$work/src"
cd "$work/src"
git fetch --quiet --depth 1 "$REPO" "$COMMIT"
git checkout --quiet FETCH_HEAD
cp "$here/config.js" config.js
cp "$here/theme.scss" theme.scss
# instance.js sets this instance's address, name and extent before the bundle reads config.js.
perl -0pi -e 's|<head>|<head>\n\t\t<script src="./instance.js"></script>|' public/index.html
perl -pi -e 's|href="./logo.png"|href="./logo.svg"|; s|type="image/png" ||' public/index.html
# GeoService's stylesheet and script, first in the body so the stylesheet comes after the
# editor's own in the head.
cp "$here/geoservice.css" "$here/geoservice.js" public/
perl -0pi -e 's|<body>|<body>\n\t\t<link rel="stylesheet" href="./geoservice.css" />\n\t\t<script src="./geoservice.js"></script>|' public/index.html
# The GeoService logo, white on the editor's header colour.
sed 's/<svg /<svg xmlns="http:\/\/www.w3.org\/2000\/svg" /; s/currentColor/#ffffff/g' \
  "$root/open_geo_service/static/geoservice_logo.svg" > public/logo.svg
rm public/logo.png

npm ci --no-audit --no-fund
# A relative public path, so the same build works under any mount prefix (/nepal/openeo/).
CLIENT_URL=./ npm run build >/dev/null

# Source maps and the bundle report are for the editor's developers, not for serving.
find dist -name '*.map' -delete
rm -f dist/report.html
# Font Awesome as the editor loads it: solid icons, and brand icons for sharing.
find dist/fontawesome -type f ! -name 'fontawesome.min.css' ! -name 'solid.min.css' ! -name 'brands.min.css' \
  ! -name 'fa-solid-900.woff2' ! -name 'fa-brands-400.woff2' -delete

rm -rf "$out"
mkdir -p "$out"
cp -R dist/. "$out/"
cp LICENSE "$out/LICENSE"
printf 'openEO Web Editor %s (%s), %s\nBuilt by openeo-editor/build.sh. Apache License 2.0, see LICENSE.\n' \
  "$VERSION" "$COMMIT" "$REPO" > "$out/VERSION.txt"
du -sh "$out"
