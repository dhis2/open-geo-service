# The web app (app/): Node is needed only to build it, so it stays out of the final image.
FROM node:22-slim AS app
WORKDIR /src/app
COPY app/package.json app/package-lock.json ./
# The app's own packages (npm workspaces) must be in place for npm ci to link them.
COPY app/packages/open-geo-service/package.json ./packages/open-geo-service/
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund
COPY app/ ./
RUN npm run build

# The openEO Web Editor, built from its pinned version (openeo-editor/build.mjs); like the app's,
# this stage stays out of the final image.
FROM node:22-slim AS openeo-editor
WORKDIR /src
COPY openeo-editor/ openeo-editor/
COPY open_geo_service/static/geoservice_logo.svg open_geo_service/static/
RUN --mount=type=cache,target=/root/.npm node openeo-editor/build.mjs

FROM ghcr.io/astral-sh/uv:0.13-python3.12-trixie-slim

# Compile Python bytecode for faster startup (.venv only)
ENV UV_COMPILE_BYTECODE=1
# Use copy mode to avoid hardlink issues across the uv cache mount
ENV UV_LINK_MODE=copy
# Prevent Python from writing .pyc files at runtime
ENV PYTHONDONTWRITEBYTECODE=1
ENV MPLCONFIGDIR=/tmp

# build-essential + cython3 + libgeos/libproj headers: cartopy ships no aarch64
#   wheel, so it builds from source when the image targets ARM64.
# libeccodes: the `eccodes` wheel is pure-Python and dlopens the system library
#   at runtime (it bundles nothing) on every architecture.
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt,sharing=locked \
    apt-get update && apt-get upgrade -y && \
    apt-get install -y --no-install-recommends \
        git curl \
        build-essential cython3 \
        libgeos-dev libproj-dev libeccodes-dev

RUN groupadd --gid 999 geoservice && \
    useradd --create-home --shell /usr/sbin/nologin --uid 999 --gid 999 geoservice

WORKDIR /app

COPY pyproject.toml uv.lock .python-version ./
COPY open_geo_service/ open_geo_service/
COPY --from=app /src/open_geo_service/app/ open_geo_service/app/
COPY --from=openeo-editor /src/open_geo_service/openeo/editor/ open_geo_service/openeo/editor/
COPY README.md LICENSE ./

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --extra server --extra dhis2 && \
    python -m compileall -q open_geo_service/

RUN mkdir -p /app/data/artifacts && \
    printf '[]\n' > /app/data/artifacts/records.json && \
    chown -R geoservice:geoservice /app/data

ENV PORT=9000
ENV PATH="/app/.venv/bin:$PATH"

USER geoservice

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -f http://localhost:${PORT}/ready || exit 1

# exec form (JSON) so the server is PID 1 and receives signals directly, with no
# shell process between init and uvicorn. The geoservice entry point reads
# HOST and PORT from the environment (PORT defaults to 9000, set above).
CMD ["geoservice"]
