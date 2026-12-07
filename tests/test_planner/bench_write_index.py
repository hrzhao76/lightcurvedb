"""
How much slower is a daily write with the new index?

Needs repro_slow_lightcurve.py in the same folder, and its `load` step done.

    python bench_write_index.py --n-object 100

Writes N new days with the repo's own create_batch() into two temporary copies:
one with the repo's current indexes, one that also has the new index. The frozen
databases are only copied, never changed; the copies are dropped at the end.
"""

import argparse
import asyncio
import random
import statistics
import time
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import psycopg
from psycopg.conninfo import make_conninfo

from lightcurvedb.models.flux import FluxMeasurement
from lightcurvedb.storage.postgres.flux import PostgresFluxMeasurementStorage
from repro_slow_lightcurve import DEFAULT_URL, INSTRUMENTS, one_connection


def one_day(source_ids, day):
    """One new measurement per source per instrument, as on a normal day."""
    t = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(days=day)
    batch = [
        FluxMeasurement(
            measurement_id=uuid4(), frequency=inst.frequency, module=inst.module,
            source_id=s, time=t, ra=0.0, dec=0.0,
            ra_uncertainty=0.1, dec_uncertainty=0.1, flux=random.random(), flux_err=0.1,
        )
        for s in source_ids
        for inst in INSTRUMENTS
    ]  # fmt: skip
    random.shuffle(batch)
    return batch


async def bench(now_url, new_url, days, mode):
    async with one_connection(now_url) as p_now, one_connection(new_url) as p_new:
        async with p_now.connection() as conn:
            cur = await conn.execute("SELECT source_id FROM sources")
            source_ids = [r[0] for r in await cur.fetchall()]
        pools = {"now": p_now, "new": p_new}
        ms = {"now": [], "new": []}
        print(f"{len(source_ids) * len(INSTRUMENTS):,} rows per day, mode={mode}")
        print(" day   current index    + new index")
        for day in range(days + 1):  # day 0 is a warm-up and is not counted
            batch = one_day(source_ids, day)
            # Same rows into both, taking turns to go first
            for k in ["now", "new"] if day % 2 else ["new", "now"]:
                t0 = time.perf_counter()
                await PostgresFluxMeasurementStorage(pools[k]).create_batch(
                    batch, bulk_insert_mode=mode
                )
                elapsed = (time.perf_counter() - t0) * 1000
                if day:
                    ms[k].append(elapsed)
            if day:
                a, b = ms["now"][-1], ms["new"][-1]
                print(f"{day:4d} {a:12.0f} ms {b:11.0f} ms", flush=True)
    a, b = statistics.median(ms["now"]), statistics.median(ms["new"])
    print(f"\nmedian {a:10.0f} ms {b:11.0f} ms   -> {100 * (b / a - 1):+.0f}%")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--n-object", type=int, default=100)
    p.add_argument("--days", type=int, default=20)
    p.add_argument("--mode", choices=["json", "csv", "unnest"], default="json",
                   help="how the repo inserts; json is the repo's default")  # fmt: skip
    p.add_argument("--url", default=DEFAULT_URL)
    args = p.parse_args()

    src = f"lc_repro_n{args.n_object}"
    copies = {"lc_write_test_now": src, "lc_write_test_new": f"{src}_indexed"}
    with psycopg.connect(args.url, autocommit=True) as admin:
        try:
            for copy, original in copies.items():
                admin.execute(f"DROP DATABASE IF EXISTS {copy}")
                print(f"copying {original} ...", flush=True)
                admin.execute(f"CREATE DATABASE {copy} TEMPLATE {original}")
            urls = [make_conninfo(args.url, dbname=c) for c in copies]
            asyncio.run(bench(*urls, args.days, args.mode))
        finally:
            for copy in copies:
                admin.execute(f"DROP DATABASE IF EXISTS {copy} WITH (FORCE)")


if __name__ == "__main__":
    main()