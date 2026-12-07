"""
Reproducer: lightcurve queries get slower from the 11th call on a connection.

Step 0. Start a Postgres 18 that keeps its data (once):

    docker run -d --name lc_repro -e POSTGRES_PASSWORD=password \\
        -p 127.0.0.1:5544:5432 -v lc_repro_data:/var/lib/postgresql postgres:18-alpine

Step 1. Load the data (once). It is then frozen: read-only, fixed statistics.

    python repro_slow_lightcurve.py load --n-object 100

Step 2. Test, as often as you like. Never changes the data.

    python repro_slow_lightcurve.py test --n-object 100

Each N gets two databases: lc_repro_nN (repo's indexes only) and
lc_repro_nN_indexed (identical copy + the proposed index).
"""

import argparse
import asyncio
import random
import statistics
import time
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import numpy as np
import psycopg
from psycopg.conninfo import make_conninfo
from psycopg_pool import AsyncConnectionPool

from lightcurvedb.models.flux import FluxMeasurement
from lightcurvedb.models.instrument import Instrument
from lightcurvedb.simulation.fluxes import generate_fluxes_fixed_source_core
from lightcurvedb.simulation.sources import create_fixed_sources
from lightcurvedb.storage.postgres.backend import generate_postgres_backend
from lightcurvedb.storage.postgres.flux import PostgresFluxMeasurementStorage
from lightcurvedb.storage.postgres.lightcurves import PostgresLightcurveProvider

DEFAULT_URL = "postgresql://postgres:password@127.0.0.1:5544/postgres"

CALLS = 16
FAST_CALLS = 10  # 5 unprepared + 5 prepared with custom plans
DAYS = 365
NEW_INDEX = (
    "CREATE INDEX idx_flux_source_freq_time "
    "ON flux_measurements (source_id, frequency, time)"
)
INSTRUMENTS = [
    Instrument(
        frequency=f, module=f"i{m}", telescope="lat", instrument="latr", details={}
    )
    for m in range(1, 14)
    for f in ([90, 150] if m <= 8 else [220, 280] if m <= 12 else [30, 40])
]


def one_connection(url, **kwargs):
    """A one-connection pool, so every call counts toward the same switch."""
    return AsyncConnectionPool(url, min_size=1, max_size=1, open=False, kwargs=kwargs)


def db_exists(admin, name):
    return admin.execute(
        "SELECT 1 FROM pg_database WHERE datname = %s", (name,)
    ).fetchone()


def freeze(url):
    """Fix the table contents and planner statistics, then make it read-only."""
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("ALTER TABLE flux_measurements SET (autovacuum_enabled = false)")
        conn.execute("VACUUM (FREEZE, ANALYZE)")
        db = conn.info.dbname
        conn.execute(f"ALTER DATABASE {db} SET default_transaction_read_only = on")


async def fill(url, n_object):
    async with one_connection(url) as pool:
        backend = await generate_postgres_backend(pool)
        await backend.instruments.create_batch(INSTRUMENTS)
        source_ids = await create_fixed_sources(n_object, backend)

        start = datetime(2025, 1, 1, tzinfo=timezone.utc)
        curves = {
            s: generate_fluxes_fixed_source_core(
                start, timedelta(days=1), DAYS, INSTRUMENTS
            )
            for s in source_ids
        }
        # Insert one day at a time, as observations would arrive. Each source's
        # rows end up spread over the table rather than stored side by side.
        for day in range(DAYS):
            batch = [
                FluxMeasurement(
                    measurement_id=uuid4(), frequency=inst.frequency,
                    module=inst.module, source_id=s, time=times[day],
                    ra=0.0, dec=0.0, ra_uncertainty=0.1, dec_uncertainty=0.1,
                    flux=float(fluxes[i][day]), flux_err=0.1,
                )
                for s, (times, fluxes) in curves.items()
                for i, inst in enumerate(INSTRUMENTS)
            ]  # fmt: skip
            random.shuffle(batch)
            await backend.fluxes.create_batch(batch, bulk_insert_mode="json")
            if day % 30 == 0:
                print(f"  day {day}/{DAYS}", flush=True)


def load(url, n_object):
    name = f"lc_repro_n{n_object}"
    with psycopg.connect(url, autocommit=True) as admin:
        if not db_exists(admin, name):
            random.seed(n_object)
            np.random.seed(n_object)
            rows = n_object * len(INSTRUMENTS) * DAYS
            print(f"[{name}] loading {rows:,} measurements ...", flush=True)
            t0 = time.perf_counter()
            # Load under a temporary name, so an interrupted load is never used
            tmp = f"{name}_loading"
            admin.execute(f"DROP DATABASE IF EXISTS {tmp}")
            admin.execute(f"CREATE DATABASE {tmp}")
            tmp_url = make_conninfo(url, dbname=tmp)
            asyncio.run(fill(tmp_url, n_object))
            freeze(tmp_url)
            admin.execute(f"ALTER DATABASE {tmp} RENAME TO {name}")
            print(f"[{name}] frozen, {time.perf_counter() - t0:.0f} s", flush=True)
        else:
            print(f"[{name}] already loaded, skipping")

        indexed = f"{name}_indexed"
        if not db_exists(admin, indexed):
            tmp = f"{indexed}_loading"
            admin.execute(f"DROP DATABASE IF EXISTS {tmp}")
            admin.execute(f"CREATE DATABASE {tmp} TEMPLATE {name} STRATEGY file_copy")
            tmp_url = make_conninfo(url, dbname=tmp)
            with psycopg.connect(tmp_url) as conn:
                conn.execute(NEW_INDEX)
            freeze(tmp_url)
            admin.execute(f"ALTER DATABASE {tmp} RENAME TO {indexed}")
            print(f"[{indexed}] frozen", flush=True)


def calls(lc, source_id):
    """The repo's own functions, running the repo's own SQL."""
    return {
        "get_instrument_lightcurve": lambda: lc.get_instrument_lightcurve(
            source_id, "i1", 90
        ),
        "get_frequency_lightcurve": lambda: lc.get_frequency_lightcurve(source_id, 90),
    }


async def measure(label, url, source_id, show_plan=False, **kwargs):
    print(f"\n=== {label}")
    # Warm the disk cache on a separate connection, so its calls don't count
    async with one_connection(url) as pool:
        lc = PostgresLightcurveProvider(PostgresFluxMeasurementStorage(pool))
        for call in calls(lc, source_id).values():
            await call()

    async with one_connection(url, **kwargs) as pool:
        # Build the provider directly: the full backend would try to create tables
        lc = PostgresLightcurveProvider(PostgresFluxMeasurementStorage(pool))
        for name, call in calls(lc, source_id).items():
            ms = []
            for _ in range(CALLS):
                t0 = time.perf_counter()
                await call()
                ms.append((time.perf_counter() - t0) * 1000)
            before = statistics.median(ms[:FAST_CALLS])
            after = statistics.median(ms[FAST_CALLS:])
            print(f"{name}\n  ms per call: {' '.join(f'{x:.0f}' for x in ms)}")
            print(
                f"  median of calls 1-10: {before:.1f} ms | "
                f"calls 11-{CALLS}: {after:.1f} ms | {after / before:.1f}x"
            )

        async with pool.connection() as conn:
            rows = await (
                await conn.execute(
                    "SELECT name, generic_plans, custom_plans "
                    "FROM pg_prepared_statements "
                    "WHERE statement ILIKE '%limit%' ORDER BY prepare_time"
                )
            ).fetchall()
            for _, generic, custom in rows:
                print(f"  prepared: {custom} custom plans, {generic} generic plans")
            if show_plan and rows:
                print("\n  Plan of get_instrument_lightcurve on its next call:")
                plan = await conn.execute(
                    f"EXPLAIN (ANALYZE, BUFFERS) EXECUTE \"{rows[0][0]}\""
                    f"('{source_id}', 'i1', 90, 1000000)"
                )
                for (line,) in await plan.fetchall():
                    print("   ", line)


async def test(url, n_object):
    base = make_conninfo(url, dbname=f"lc_repro_n{n_object}")
    indexed = make_conninfo(url, dbname=f"lc_repro_n{n_object}_indexed")
    try:
        psycopg.connect(indexed).close()
        with psycopg.connect(base) as conn:
            sid, name = conn.execute(
                "SELECT source_id, name FROM sources ORDER BY name LIMIT 1"
            ).fetchone()
    except psycopg.OperationalError as e:
        raise SystemExit(f"Cannot open the data for n_object={n_object}: {e}")

    print(f"\n########## n_object = {n_object} (source {name}) ##########")
    await measure("1. Repo as it is now", base, sid, show_plan=True)
    await measure(
        "2. Same code, reusable plans turned off",
        base, sid, options="-c plan_cache_mode=force_custom_plan", show_plan=True,
    )  # fmt: skip
    await measure("3. Repo as it is now + new index", indexed, sid, show_plan=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("step", choices=["load", "test"])
    p.add_argument("--n-object", type=int, nargs="+", default=[100])
    p.add_argument("--url", default=DEFAULT_URL, help="Postgres server (admin user)")
    args = p.parse_args()
    for n in args.n_object:
        if args.step == "load":
            load(args.url, n)
        else:
            asyncio.run(test(args.url, n))


if __name__ == "__main__":
    main()