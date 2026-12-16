LightcurveDB
============

LightcurveDB stores lightcurves, source catalogs and map catalogs together on
every backend. A fixed source has one row and one UUID shared by the catalog
and its measurements.

Installation - first download the git repository, then

```
uv pip install -e .
```

### Choosing a backend

Set `LIGHTCURVEDB_BACKEND_TYPE` to `postgres` (the default), `timescale`,
`sqlite`, or `parquet`. To initialize a local SQLite database on a
processing host, run

```sh
export LIGHTCURVEDB_BACKEND_TYPE=sqlite
export LIGHTCURVEDB_SQLITE_PATH=/data/transients/catalog.sqlite
lightcurvedb-setup
```

| Data | Contents | Python access |
| --- | --- | --- |
| `lightcurves` | Instruments, measurements, cutouts, unassigned detections and lightcurve queries | `backend.fluxes`, `backend.cutouts`, `backend.lightcurves` |
| `sources` | Fixed sources, solar system objects, ephemerides and registered lookup services | `backend.sources` |
| `maps` | Map products, coadds, TODs, coverage, pointing, pipeline status and their links | `backend.maps` |

PostgreSQL and TimescaleDB use the configured `LIGHTCURVEDB_POSTGRES_*`
connection settings. SQLite uses one database file.
Parquet uses `LIGHTCURVEDB_PARQUET_BASE_PATH` for typed catalog files and
the existing per-source observation files.

Parquet catalog reads filter the files directly. Writes update the affected
catalog files individually. Use one writer per Parquet directory.

SQL catalog writes propagate the driver's constraint exceptions. Python callers
can catch `sqlite3.IntegrityError` on SQLite or `psycopg.IntegrityError` on
PostgreSQL and TimescaleDB. Parquet reports catalog conflicts as `CatalogConflict`.

```python
from lightcurvedb.config import Settings
from lightcurvedb.models.source_catalog import SolarSystemObject

async def monitor_ceres():
    async with Settings().backend as backend:
        return await backend.sources.create_sso(
            SolarSystemObject(name="Ceres", mpc_id=1, monitored=True),
        )
```

Install `lightcurvedb[source-tools,map-tools]` for catalog ingestion,
the SOCat HTTP and pickle clients, and the MapCat processing utilities.
The catalog data models and storage adapters ship in the base package.
The operational guides cover the [source catalog](docs/socat.md) and
[map catalog](docs/mapcat.md).

### Updating catalog callers

LightcurveDB 0.2 replaces the standalone catalogs' ORM tables and sessions.
Use the Pydantic records in `lightcurvedb.models.mapcat` with `backend.maps`
for map operations. Synchronous map processors can use
`lightcurvedb.toolkit.maps.settings.Settings().client` to call the same map storage.
Source clients can use `socat.client.db.Client` for Astropy coordinates and times,
or call `backend.sources` directly.
The `socat` and `mapcat` Python import names and command names ship in
the LightcurveDB wheel. For a coordinated source checkout, install
the LightcurveDB checkout with both extras before installing the pipeline.
Publish LightcurveDB 0.2 to the installation team's package index before
releasing the standalone 2.0 compatibility distributions that depend on it.

### Simulation

You can spin up an ephemeral instance of the database with the

```
lightcurvedb-ephemeral
```

tool. This uses `testcontainers`. It will print connection information.

The ephemeral command also creates deterministic fixtures for unassigned-source
cross-matching. The default set includes fixed catalogue-like and unmatched
sources, a moving source, and a nearby pair for merge review. The fixture count
must be at least six to retain every scenario; use `--unassigned-seed` to
reproduce the simulated source values. Fixture IDs use UUID7. For a fast,
unassigned-only Parquet fixture
database:

```
lightcurvedb-ephemeral --backend parquet --number 0 --unassigned-number 6 \
--unassigned-measurements 10 --unassigned-seed 20260722
```

### Candidate sources, measurements and cutouts

Create a candidate with `backend.unassigned_sources.create`. Candidates and
catalog sources share one `source_id` namespace. To record a detection awaiting
review, use its source UUID and `assignment=1` on the flux and cutout. Give both
the same `measurement_id`. All observation writers preserve the supplied
assignment. The default is `0` for `FluxMeasurement` and `Cutout` and `1` for
`UnassignedFluxMeasurement`.

`assignment` is a signed 64-bit integer on each flux measurement and cutout.
Python callers can use `PhotometryAssignment` from `lightcurvedb.models`.
The values also apply to JSON and Parquet uploads and downloads.

| Value | Python name | Meaning | Catalog lightcurves | Candidate history |
| --- | --- | --- | --- | --- |
| 0 | `FORCED` | Forced photometry at the position of an existing catalog source | Yes | No |
| 1 | `UNASSIGNED` | A detection awaiting assignment | No | Yes |
| 2 | `ASSIGNED` | A detection accepted into the catalog | Yes | Yes |
| 3 | `NOISE` | A detection classified as noise | No | Yes |
| 4 | `DETACHED` | An accepted detection whose entry was explicitly removed from candidate history | Yes | No |

Use `backend.unassigned_fluxes.get_for_source(candidate_id)` for the detection
history and `backend.cutouts.retrieve_cutouts_for_source(candidate_id, unassigned=True)`
for its images. Accepting a candidate changes its pending fluxes and cutouts
from `1` to `2`. The decision returns the original `source_id` and the review `outcome`.
A noise decision changes them from `1` to `3`. Measurement IDs, cutout pixels
and both quality masks survive either decision. Quality filtering also applies
when computing binned lightcurves.

A noise detection can reference a catalog source. When a source has both a
catalog entry and a review record, removing either one preserves its fluxes,
cutouts and their assignment codes. The source row itself can be deleted once
no flux or cutout references its UUID.

Deleting an accepted flux from the catalog returns it to `1` in review history.
Delete its catalog cutout first if one is attached. Removing an accepted
detection from review history changes its flux and associated cutout to `4`.
This preserves their origin as detections when later exported alongside forced
photometry.

**Other classifications.** Merging a candidate changes the owner of its pending
detections. They keep code `1` until the target candidate receives a decision.
An ambiguous match can likewise stay at `1`. Both a novel source and an
external catalog match use `2` on their observations. The source review record
distinguishes those decisions and stores the matching evidence. Quality issues
belong in `flags` and `flag_overrides`. Writers store other integer codes as
supplied. Those codes have no defined classification and are excluded from
catalog lightcurves and candidate history.

On Parquet, a merge moves pending fluxes and cutouts into the target source’s
files. Other observations stay with their current source. Promotion updates the
assignment in the same source’s files because the source UUID stays the same.
Each file is written independently.

### Measurement and cutout flags

Flux measurements (including unassigned detections) and cutouts each carry two
independent unsigned 32-bit integers, `flags` and `flag_overrides`. Both default
to zero. A set override bit suppresses only the flag at the same bit position.
For example, `flags=5` and `flag_overrides=1` leave bit 2 active, while
`flag_overrides=5` clears the flagged status. Both original masks remain
available. In Python, use `measurement.flagged` or `cutout.flagged` to test
whether any flag is active. In SQL the predicate is
`(flags & ~flag_overrides) <> 0`.

Flux and cutout Parquet writers store both mask columns as `UINT_32`.
Write zero for a clear mask.
Text labels in `extra.flags` are metadata. Unbinned lightcurves return both
masks for each measurement. Binned lightcurves use only measurements with
zero active flags. Fully overridden measurements contribute normally. A bin
with no eligible measurements produces no point.

Run `lightcurvedb-setup` to initialize an empty PostgreSQL or TimescaleDB
database. TimescaleDB applies the flag filter in its 1-, 7-, and 30-day
continuous aggregates. The source-catalog median uses the filtered 30-day
aggregate.

Edits to already materialized measurements, including mask changes, become
visible in the aggregates on refresh. The daily, weekly, and 30-day policies
look back 3, 21, and 90 days respectively. For older edits, refresh the full
affected buckets in each view. For example, to refresh the weekly bucket
containing a measurement from January 15, run this outside a transaction.

```sql
CALL refresh_continuous_aggregate(
    'flux_weekly',
    time_bucket('7 days', TIMESTAMPTZ '2026-01-15 12:00 UTC'),
    time_bucket('7 days', TIMESTAMPTZ '2026-01-15 12:00 UTC') + INTERVAL '7 days'
);
```

Use `flux_daily` with `1 day` and `flux_monthly` with `30 days` for the
corresponding daily and 30-day refreshes.
