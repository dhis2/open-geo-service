# Plugins

Files here add to this instance, or replace a built-in with the same id. Each kind has its own folder:

- `rasters/`: raster dataset templates (`.yaml`) and their plugin classes (`.py`)
- `vectors/`: vector dataset templates (`.yaml`) and feature providers (`.py`)
- `tables/`: table dataset templates (`.yaml`), with table schemas in `tables/schemas/`
- `processes/`: processes (`.py`)
- `workflows/`: workflows (`.json`)
- `exports/`: export plugins (`.py`)

How to write one, and when a change needs a restart: https://open-geo-service.dhis2.org/plugins/
