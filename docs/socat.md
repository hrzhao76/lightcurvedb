# Source catalog

Install `lightcurvedb[source-tools]` for the SOCat client and
ingestion commands. For a local source catalog, select a SQLite file and
initialize the database.

```sh
export LIGHTCURVEDB_BACKEND_TYPE=sqlite
export LIGHTCURVEDB_SQLITE_PATH=/data/transients.sqlite
lightcurvedb-setup
socat-act-fits --file point_sources.fits
```

The database also stores lightcurves and maps. Select `parquet` and
`LIGHTCURVEDB_PARQUET_BASE_PATH` to
store the catalog in `sources.parquet`, `solarsystem_objects.parquet`,
`moving_sources.parquet` and `astroquery_services.parquet`.
Reading `sources.parquet` with pandas gives a frame indexed by the string
`source_id`. Each row includes the catalog flux in `flux_mjy` and the
`monitored` and `pointing` flags alongside the source coordinates.

## Query fixed and moving sources

SOCat and LightcurveDB use the same UUID for each fixed source. Source
lookups accept an external `socat_id` alias. The native source UUID takes
precedence if it coincides with another row's alias.
Fixed-source right ascension is stored in `[-180, 180)` degrees. Ephemeris
points use `[0, 360)` degrees. Both use ICRS declination in `[-90, 90]` degrees.
Native ephemeris records require a timezone-aware time and store it in UTC.
The fixed source's `flux_mjy` is its reference catalog flux density in mJy.
`monitored` and `pointing` select targets for forced photometry and pointing.
The astronomy client accepts Astropy coordinates, quantities and times.

```python
import astropy.units as u
from astropy.coordinates import ICRS
from astropy.time import Time
from socat.client.settings import SOCatClientSettings

catalog = SOCatClientSettings().client
bounds = dict(lower_left=ICRS(358 * u.deg, -5 * u.deg),
              upper_right=ICRS(2 * u.deg, 5 * u.deg))
fixed = catalog.get_box_fixed(**bounds)
targets = catalog.get_box(**bounds, t_min=Time("2025-02-01"), t_max=Time("2025-02-02"))
```

A box can cross RA zero. Moving objects are selected by ephemeris positions
within the inclusive time window. Each returned generator evaluates positions
with `at_time(t)` between its stored ephemeris samples. Native applications use `backend.sources` for fixed sources, solar-system
objects, ephemerides and the Astroquery service registry.

## Ingestion and client choices

The callable ingestion tools live in `lightcurvedb.toolkit.sources`.

`socat-text` and `socat-websky-csv` import fixed sources. `socat-jpl-parquet`
and `socat-mpc-parquet` import ephemerides. The historical spelling
`socat-jpl-parqet` also works. `socat-build-db` builds a fresh
SQLite source catalog from ACT FITS and JPL Parquet inputs. It accepts
`--build-dir` and `--resume` for interrupted builds. Each command documents
its input format and arguments in `--help`.

The default client reads LightcurveDB's settings. An explicitly configured
`SOCAT_MODEL_DATABASE_NAME` or `SOCAT_MODEL_DATABASE_TYPE` selects the
standalone client's database location. Existing processes using a pickled
catalog can select `SOCAT_CLIENT_CLIENT_TYPE=pickle` and
`SOCAT_CLIENT_PICKLE_PATH`.

LightServe serves catalog reads and LightGest handles writes. The local stack
exposes their API references at `http://localhost:8000/docs` and
`http://localhost:8001/docs`. Configure a remote catalog client with

```sh
export SOCAT_CLIENT_CLIENT_TYPE=http
export SOCAT_CLIENT_HOSTNAME=http://localhost:8000
export SOCAT_CLIENT_INGEST_HOSTNAME=http://localhost:8001
```

For authenticated deployments, supply `SOCAT_CLIENT_BEARER_TOKEN` with the
LightServe scopes for the operations the client performs. If both APIs share
one origin, the write host defaults to the read host. The HTTP and local
clients accept the same source coordinates, flux units, flags and UTC time windows.
