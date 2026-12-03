LightcurveDB
============

Python tools for managing data in the Lightcurve Database. This database stores
fluxes as a function of time for tracked objects. This package includes simulation
tools to fill the database with test data.

Installation - first download the git repository, then

```
uv pip install -e .
```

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

### Measurement and cutout flags

Flux measurements (including unassigned detections) and cutouts each carry two
independent unsigned 32-bit integers, `flags` and `flag_overrides`. Both default
to zero. A set override bit suppresses only the flag at the same bit position.
For example, `flags=5` and `flag_overrides=1` leave bit 2 active, while
`flag_overrides=5` clears the flagged status. Both original masks remain
available. In Python, use `measurement.flagged` or `cutout.flagged` to test
whether any flag is active. In SQL the predicate is
`(flags & ~flag_overrides) <> 0`.

Flux and cutout Parquet files require both mask columns with Parquet type
`UINT_32` and a value on every row. Write zero for a clear mask.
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
