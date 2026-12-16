# Map catalog

Install `lightcurvedb[map-tools]` to ingest ACT depth-one maps and calculate sky coverage. The map catalog stores map metadata and product paths. FITS maps stay in their local directories.

The map ingestion and coverage tools live in `lightcurvedb.toolkit.maps`.
The fitted corrections live in `lightcurvedb.models.pointing`.
A `PointingResidual` returns its constant or polynomial model directly in
`residual_model`; call `predict(position)` on that model to correct a sky coordinate.

For a local SQLite installation, select the database file and initialize it.

```sh
export LIGHTCURVEDB_BACKEND_TYPE=sqlite
export LIGHTCURVEDB_SQLITE_PATH=/data/transients.sqlite
export MAPCAT_DEPTH_ONE_PARENT=/data/maps
export MAPCAT_DEPTH_ONE_COADD_PARENT=/data/coadds
lightcurvedb-setup
```

The same database holds sources, lightcurves and maps. For Parquet use `LIGHTCURVEDB_BACKEND_TYPE=parquet` and `LIGHTCURVEDB_PARQUET_BASE_PATH`. Each map relation has its own file, including links between observations, maps, and coadds.

## Register and query maps

The ACT ingest command expects each intensity FITS file to have a matching `_info.hdf`. Run sky coverage after ingesting the time maps.

```sh
actingest --relative-to "$MAPCAT_DEPTH_ONE_PARENT" --glob '*/*_map.fits' --telescope act
updatesky
```

`updatesky --replace` recomputes the ten-degree sky tiles from finite, nonzero time-map pixels. Use `mapcatreset --help` for processing-status filters. `mapcatmigrate` runs the same fresh-schema setup as `lightcurvedb-setup`.

Each command writes individual catalog records. Completed writes remain if a
later one fails. Use `updatesky --replace` to recompute incomplete coverage.

If ACT ingestion stops after inserting a map, find its `DepthOneMap` by
`map_path` and compare `observations_for_map(map_id)` with the input
`_info.hdf`. For each missing observation, reuse a matching `TODDepthOne` row
or create it, then add its `TODToMap` link. Resume ingestion with the remaining
files. For an interrupted coadd registration, look up the existing coadd by its
output path and add the missing `DepthOneToCoadd` links under its `coadd_id`.

Pass a record to `create` or `update`. Each returns the stored record, including any
identifier assigned on insertion. For `get`, `find`, and `delete`, pass the record
class. A single-record lookup or deletion takes the complete primary key.

```python
from lightcurvedb.config import Settings
from lightcurvedb.models.mapcat import DepthOneMap, MapRecord, SkyCoverage

async def register_coverage(observation: DepthOneMap, x: int, y: int) -> list[MapRecord]:
    async with Settings().backend as backend:
        await backend.maps.create(observation)
        await backend.maps.create(SkyCoverage(map_id=observation.map_id, x=x, y=y))
        return await backend.maps.find(DepthOneMap, frequency=observation.frequency)
```

`backend.maps.maps_by_coverage(position)` returns depth-one maps registered in
the ten-degree tile containing an Astropy ICRS position. A list of positions
returns a corresponding list of results, preserving order.
`backend.maps.observations_for_map(map_id)` lists the input TOD records for a
depth-one map. To look up maps from SO observation IDs, use
`mapped, unlinked = await backend.maps.maps_by_observations(obs_ids)`.
`mapped` groups maps by observation ID and `unlinked` contains registered
observations with no associated maps. An unknown observation raises
`CatalogNotFound`. These lookups work with the base installation.

Synchronous clients use the same configured backend.

```python
from lightcurvedb.client.maps import get_maps_by_coverage
from lightcurvedb.client.sync import StorageClient
from lightcurvedb.config import Settings

with StorageClient(Settings()) as client:
    maps = get_maps_by_coverage(position, client)
```

The record types and all 16 relation names are defined in `lightcurvedb.models.mapcat`. Each depth-one map and coadd has a UUID. Processing status identifies exactly one of those targets. Pointing residuals belong to depth-one maps. A status reset scoped to a coadd leaves its input maps and pointing fits intact.
