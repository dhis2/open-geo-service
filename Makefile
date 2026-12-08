.DEFAULT_GOAL := help

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-15s %s\n", $$1, $$2}'

sync: ## Install all dependencies with uv (client + server + xarray extras)
	uv sync --all-extras

sync-gdal: ## Pin gdal override to the installed system libgdal version, then sync
	@GDAL_VERSION=$$(gdal-config --version 2>/dev/null) && \
		[ -n "$$GDAL_VERSION" ] || (echo "gdal-config not found — install libgdal-dev first" && exit 1) && \
		echo "System GDAL: $$GDAL_VERSION" && \
		sed -i.bak "s/\"gdal==[^\"]*\"/\"gdal==$$GDAL_VERSION\"/" pyproject.toml && \
		rm -f pyproject.toml.bak && \
		uv sync --all-extras

run: ## Start the app with uvicorn (honors PORT, default 9000)
	uv run uvicorn open_geo_service.main:service --port $${PORT:-9000} --reload --reload-include "*.html" --reload-include "*.css" --reload-include "*.js" --reload-include "*.yaml" --reload-include "*.yml"

lint: ## Check linting, formatting, and types (no autofix)
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy open_geo_service/
	uv run pyright
	uv run lint-imports

fix: ## Autofix ruff lint and format issues
	uv run ruff check --fix .
	uv run ruff format .

PYTEST_WORKERS ?= 2

test: ## Run tests with pytest in parallel (PYTEST_WORKERS, default 2)
	uv run pytest -n $(PYTEST_WORKERS) tests/

test-serial: ## Run tests with pytest in one process, to diagnose a failure
	uv run pytest tests/

test-integration: ## Fetch from every built-in data source, one at a time; needs every source's key
	uv run pytest -m integration tests/

test-s3-hosted: ## Run the S3 tests against the hosted bucket named by GEOSERVICE_TEST_S3_* in .env
	uv run pytest -n $(PYTEST_WORKERS) -m s3 --s3-hosted tests/

build-app: ## Build the web app (app/) into the package, served at /app/ (needs Node.js 22)
	cd app && npm ci --no-audit --no-fund && npm run build

dev-app: ## Serve the web app with live reload at :5173/app/, against the instance `make run` starts
	cd app && npm install --no-audit --no-fund && npm run dev

app-api-types: ## Write the API's OpenAPI document to app/openapi.json and the web app's types from it
	uv run python -c "import json; from open_geo_service.main import service; print(json.dumps(service.openapi(), indent=1, sort_keys=True))" > app/openapi.json
	cd app && npm run api-types

lint-app: ## TypeScript, ESLint and Prettier on the web app (after make build-app)
	cd app && npm run lint

test-app: ## Vitest on the web app (after make build-app)
	cd app && npm test

build-openeo-editor: ## Build the openEO Web Editor served at /openeo/ into the package (needs Node.js 22)
	node openeo-editor/build.mjs

# Compose bind-mounts this into the container; a missing file would make Docker
# create a directory at the mount point, so fail early with guidance instead.
geoservice.yaml:
	@echo "ERROR: geoservice.yaml is missing. Create it from the example:" >&2
	@echo "  cp geoservice.yaml.example geoservice.yaml" >&2
	@exit 1

start: geoservice.yaml ## Start the Docker stack (builds images first)
	docker compose up --build --remove-orphans

restart: geoservice.yaml ## Tear down, rebuild, and start the Docker stack from scratch
	docker compose down -v && docker compose build --no-cache && docker compose up --remove-orphans
