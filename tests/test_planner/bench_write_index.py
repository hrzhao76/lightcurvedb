"""
How much slower is a daily write with each scenario's extra index or statistics?

Needs the `load` step of repro_slow_lightcurve.py done for the same scenarios.

    python bench_write_index.py
    python bench_write_index.py --scenario baseline idx_source_freq_time --days 10

Writes N new days with the repo's own create_batch() into a temporary copy of
each scenario's database. Every day the same rows go into every copy, in a
rotating order. The frozen databases are only copied, never changed; the copies
are dropped at the end. By default it compares every scenario that changes the
database (has setup_sql) with `baseline`.
"""

import argparse
import asyncio
import random
import statistics
import time
from contextlib import AsyncExitStack
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import psycopg
from common import (
    DEFAULT_OUT_DIR,
    DEFAULT_SCENARIOS,
    DEFAULT_URL,
    INSTRUMENTS,
    db_url,
    flux_relation_sizes,
    load_config,
    one_connection,
    run_metadata,
    server_info,
    write_result,
)

from lightcurvedb.models.flux import FluxMeasurement
from lightcurvedb.storage.postgres.flux import PostgresFluxMeasurementStorage


def one_day(source_names, day):
    """One new measurement per source per instrument, as on a normal day.

    Rows name their source; each copy maps names to its own source_id, since
    a copy loaded on its own (at_load) has other UUIDs for the same sources.
    """
    t = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(days=day)
    rows = [(s, inst, random.random()) for s in source_names for inst in INSTRUMENTS]
    random.shuffle(rows)
    return t, rows


def for_copy(day_rows, ids):
    t, rows = day_rows
    return [
        FluxMeasurement(
            measurement_id=uuid4(), frequency=inst.frequency, module=inst.module,
            source_id=ids[name], time=t, ra=0.0, dec=0.0,
            ra_uncertainty=0.1, dec_uncertainty=0.1, flux=flux, flux_err=0.1,
        )
        for name, inst, flux in rows
    ]  # fmt: skip


async def source_ids(pool) -> dict[str, object]:
    async with pool.connection() as conn:
        cur = await conn.execute("SELECT name, source_id FROM sources")
        return dict(await cur.fetchall())


async def bench(urls: dict[str, str], days, mode):
    names = list(urls)
    ms = {k: [] for k in names}
    async with AsyncExitStack() as stack:
        pools = {
            k: await stack.enter_async_context(one_connection(u))
            for k, u in urls.items()
        }
        ids = {k: await source_ids(p) for k, p in pools.items()}
        sources = sorted(ids[names[0]])
        for k in names:
            if sorted(ids[k]) != sources:
                raise SystemExit(f"{k} has other sources than {names[0]}")
        print(f"{len(sources) * len(INSTRUMENTS):,} rows per day, mode={mode}")
        print(" day " + "".join(f"{k[:22]:>24s}" for k in names))
        for day in range(days + 1):  # day 0 is a warm-up and is not counted
            day_rows = one_day(sources, day)
            # Same rows into every copy; rotate who goes first
            order = names[day % len(names) :] + names[: day % len(names)]
            for k in order:
                batch = for_copy(day_rows, ids[k])  # built before the clock starts
                t0 = time.perf_counter()
                await PostgresFluxMeasurementStorage(pools[k]).create_batch(
                    batch, bulk_insert_mode=mode
                )
                if day:
                    ms[k].append((time.perf_counter() - t0) * 1000)
            if day:
                print(
                    f"{day:4d} " + "".join(f"{ms[k][-1]:21.0f} ms" for k in names),
                    flush=True,
                )
    return ms


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--config", default=DEFAULT_SCENARIOS, help="scenarios TOML")
    p.add_argument("--scenario", nargs="+", help="scenarios to compare")
    p.add_argument("--n-object", type=int, help="default: first of [run].n_object")
    p.add_argument("--days", type=int, help="default: [run].write_days")
    p.add_argument("--mode", choices=["json", "csv", "unnest"],
                   help="how the repo inserts; default [run].write_mode")  # fmt: skip
    p.add_argument("--url", default=DEFAULT_URL)
    p.add_argument("--out-dir", default=DEFAULT_OUT_DIR, help="write JSON results")
    args = p.parse_args()

    cfg = load_config(args.config)
    n = args.n_object or cfg.n_object[0]
    days = args.days or cfg.write_days
    mode = args.mode or cfg.write_mode
    if args.scenario:
        scenarios = cfg.pick(args.scenario)
    else:
        scenarios = cfg.pick(["baseline"]) + [s for s in cfg.scenarios if s.setup_sql]
    # Scenarios that only change settings share a database: one copy is enough
    seen: dict[str, str] = {}
    for s in scenarios:
        if s.db(n) in seen:
            print(f"skipping {s.name}: same database as {seen[s.db(n)]}")
        else:
            seen[s.db(n)] = s.name
    scenarios = [s for s in scenarios if seen[s.db(n)] == s.name]

    copies = {s.name: f"lcw_{i}" for i, s in enumerate(scenarios)}
    with psycopg.connect(args.url, autocommit=True) as admin:
        try:
            for s in scenarios:
                copy = copies[s.name]
                admin.execute(f"DROP DATABASE IF EXISTS {copy} WITH (FORCE)")
                print(f"copying {s.db(n)} ({s.name}) ...", flush=True)
                admin.execute(f"CREATE DATABASE {copy} TEMPLATE {s.db(n)}")
            urls = {name: db_url(args.url, c) for name, c in copies.items()}
            ms = asyncio.run(bench(urls, days, mode))

            sizes, server = {}, None
            for name, u in urls.items():
                with psycopg.connect(u) as conn:
                    sizes[name] = flux_relation_sizes(conn)
                    server = server or server_info(conn)
        finally:
            for copy in copies.values():
                admin.execute(f"DROP DATABASE IF EXISTS {copy} WITH (FORCE)")

    base = statistics.median(ms[scenarios[0].name])
    print("\nmedian per day")
    summary = {}
    for s in scenarios:
        med = statistics.median(ms[s.name])
        summary[s.name] = {"median_ms": med, "vs_first": med / base - 1}
        print(f"  {s.name:30s} {med:8.0f} ms  {100 * (med / base - 1):+5.0f}%")

    write_result(args.out_dir, "write", {
        "kind": "write",
        "scenario": "+".join(s.name for s in scenarios) if len(scenarios) < 4 else "multi",
        "scenarios": [vars(s) for s in scenarios],
        "n_object": n,
        "days": days,
        "mode": mode,
        "meta": run_metadata(),
        "server": server,
        "relation_sizes_after": sizes,
        "summary": summary,
        "ms": ms,
    })  # fmt: skip


if __name__ == "__main__":
    main()
