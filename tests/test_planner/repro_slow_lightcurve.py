"""
Reproducer: lightcurve queries get slower from the 11th call on a connection.

Step 0. Start a Postgres 18 that keeps its data (once):

    docker run -d --name lc_repro -e POSTGRES_PASSWORD=password \\
        -p 127.0.0.1:5544:5432 -v lc_repro_data:/var/lib/postgresql postgres:18-alpine

Step 1. Load the data and build one copy per scenario that changes the database.
Skips whatever already exists. The data is frozen: read-only, fixed statistics.

    python repro_slow_lightcurve.py load

Step 2. Test, as often as you like. Never changes the data.

    python repro_slow_lightcurve.py test
    python repro_slow_lightcurve.py test --scenario baseline idx_source_freq_time
    python repro_slow_lightcurve.py test --n-object 2048 --out-dir results/

Scenarios, data sizes and call counts are in scenarios.toml (--config to use
another file). With --out-dir (or LCB_OUT_DIR) each scenario also writes a JSON
file with every timing, the plan counts and the plan itself.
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
from common import (
    DAYS,
    DEFAULT_OUT_DIR,
    DEFAULT_SCENARIOS,
    DEFAULT_URL,
    INSTRUMENTS,
    Config,
    Scenario,
    build_scenario_db,
    data_db,
    db_exists,
    db_url,
    flux_relation_sizes,
    freeze,
    load_config,
    one_connection,
    run_metadata,
    server_info,
    write_result,
)
from psycopg import sql

from lightcurvedb.models.flux import FluxMeasurement
from lightcurvedb.simulation.fluxes import generate_fluxes_fixed_source_core
from lightcurvedb.simulation.sources import create_fixed_sources
from lightcurvedb.storage.postgres.backend import generate_postgres_backend
from lightcurvedb.storage.postgres.flux import PostgresFluxMeasurementStorage
from lightcurvedb.storage.postgres.lightcurves import PostgresLightcurveProvider

LIMIT = 1000000  # the repo's default

# The repo's own functions, running the repo's own SQL. `explain` gives the
# values of the prepared statement's parameters, in the order psycopg numbers
# them ($1, $2, ...), to show the plan of the next call.
FUNCTIONS = {
    "get_instrument_lightcurve": {
        "call": lambda lc, sid: lc.get_instrument_lightcurve(sid, "i1", 90),
        "explain": lambda sid: [sid, "i1", 90, LIMIT],
    },
    "get_frequency_lightcurve": {
        "call": lambda lc, sid: lc.get_frequency_lightcurve(sid, 90),
        "explain": lambda sid: [sid, 90, LIMIT],
    },
}


# --------------------------------------------------------------------------- #
# load
# --------------------------------------------------------------------------- #


async def fill(url, n_object, setup_sql=()):
    async with one_connection(url) as pool:
        backend = await generate_postgres_backend(pool)
        # An at_load scenario's changes, made on the empty tables
        async with pool.connection() as conn:
            for statement in setup_sql:
                await conn.execute(statement)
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


def load_data(admin, url, n_object, name, setup_sql=()):
    """Fill and freeze one database, once. Same seeds: same values and order, new UUIDs."""
    if db_exists(admin, name):
        print(f"[{name}] already loaded, skipping")
        return
    random.seed(n_object)
    np.random.seed(n_object)
    rows = n_object * len(INSTRUMENTS) * DAYS
    print(f"[{name}] loading {rows:,} measurements ...", flush=True)
    t0 = time.perf_counter()
    # Load under a temporary name, so an interrupted load is never used
    tmp = f"{name}_tmp"
    admin.execute(f"DROP DATABASE IF EXISTS {tmp}")
    admin.execute(f"CREATE DATABASE {tmp}")
    tmp_url = db_url(url, tmp)
    asyncio.run(fill(tmp_url, n_object, setup_sql))
    freeze(tmp_url)
    admin.execute(f"ALTER DATABASE {tmp} RENAME TO {name}")
    print(f"[{name}] frozen, {time.perf_counter() - t0:.0f} s", flush=True)


def load(url, n_object, scenarios: list[Scenario]):
    with psycopg.connect(url, autocommit=True) as admin:
        load_data(admin, url, n_object, data_db(n_object))
        for scenario in scenarios:
            if scenario.at_load and scenario.setup_sql:
                load_data(
                    admin, url, n_object, scenario.db(n_object), scenario.setup_sql
                )
            else:
                build_scenario_db(admin, url, scenario, n_object)


# --------------------------------------------------------------------------- #
# test
# --------------------------------------------------------------------------- #


async def prepared(conn) -> dict[str, tuple[int, int]]:
    rows = await (
        await conn.execute(
            "SELECT name, generic_plans, custom_plans FROM pg_prepared_statements"
        )
    ).fetchall()
    return {name: (generic, custom) for name, generic, custom in rows}


async def explain(conn, stmt, params):
    query = sql.SQL("EXPLAIN (ANALYZE, BUFFERS, FORMAT {fmt}) EXECUTE {stmt}({args})")
    args = sql.SQL(", ").join(sql.Literal(p) for p in params)
    out = {}
    for fmt in ("TEXT", "JSON"):
        cur = await conn.execute(
            query.format(fmt=sql.SQL(fmt), stmt=sql.Identifier(stmt), args=args)
        )
        rows = await cur.fetchall()
        out[fmt.lower()] = (
            "\n".join(r[0] for r in rows) if fmt == "TEXT" else rows[0][0]
        )
    return out


async def one_connection_run(url, scenario, cfg, source_id, want_plan):
    """Call each function cfg.calls times on one fresh connection."""
    out = {}
    async with one_connection(url, **scenario.connect_kwargs()) as pool:
        # Build the provider directly: the full backend would try to create tables
        lc = PostgresLightcurveProvider(PostgresFluxMeasurementStorage(pool))
        for name, fn in FUNCTIONS.items():
            async with pool.connection() as conn:
                before = await prepared(conn)
            ms = []
            for _ in range(cfg.calls):
                t0 = time.perf_counter()
                await fn["call"](lc, source_id)
                ms.append((time.perf_counter() - t0) * 1000)
            async with pool.connection() as conn:
                new = {
                    k: v for k, v in (await prepared(conn)).items() if k not in before
                }
                rec = {
                    "ms": ms,
                    "generic_plans": sum(g for g, _ in new.values()),
                    "custom_plans": sum(c for _, c in new.values()),
                    "plan": None,
                }
                if want_plan and len(new) == 1:
                    (stmt,) = new
                    rec["plan"] = await explain(conn, stmt, fn["explain"](source_id))
            out[name] = rec
    return out


def split(ms, fast_calls):
    return statistics.median(ms[:fast_calls]), statistics.median(ms[fast_calls:])


async def test_scenario(url, scenario: Scenario, cfg: Config, n_object, out_dir):
    dbname = scenario.db(n_object)
    url_db = db_url(url, dbname)
    try:
        with psycopg.connect(url_db) as conn:
            sources = conn.execute(
                "SELECT source_id, name FROM sources ORDER BY name LIMIT %s",
                (cfg.n_sources,),
            ).fetchall()
            sizes = flux_relation_sizes(conn)
            server = server_info(conn)
    except psycopg.OperationalError as e:
        raise SystemExit(
            f"Cannot open {dbname} (scenario {scenario.name}, n_object={n_object}). "
            f"Run `load` first.\n{e}"
        )

    print(f"\n=== {scenario.name}: {scenario.description}  [{dbname}]", flush=True)

    # Warm the cache on a separate connection, so its calls don't count
    async with one_connection(url_db) as pool:
        lc = PostgresLightcurveProvider(PostgresFluxMeasurementStorage(pool))
        for sid, _ in sources:
            for fn in FUNCTIONS.values():
                await fn["call"](lc, sid)

    runs = []
    for rep in range(cfg.repeats):
        for i, (sid, sname) in enumerate(sources):
            want_plan = rep == 0 and i == 0
            res = await one_connection_run(url_db, scenario, cfg, sid, want_plan)
            runs.append({"repeat": rep, "source": sname, "source_id": sid, **res})

    summary = {}
    for name in FUNCTIONS:
        befores, afters = zip(*(split(r[name]["ms"], cfg.fast_calls) for r in runs))
        generic = sum(r[name]["generic_plans"] for r in runs)
        custom = sum(r[name]["custom_plans"] for r in runs)
        summary[name] = {
            "median_before_ms": statistics.median(befores),
            "median_after_ms": statistics.median(afters),
            "generic_plans": generic,
            "custom_plans": custom,
        }
        s = summary[name]
        print(
            f"  {name:27s} calls 1-{cfg.fast_calls}: {s['median_before_ms']:6.1f} ms"
            f" | calls {cfg.fast_calls + 1}-{cfg.calls}: {s['median_after_ms']:6.1f} ms"
            f" | {s['median_after_ms'] / s['median_before_ms']:4.1f}x"
            f" | plans: {custom} custom, {generic} generic"
        )
    first = runs[0]["get_instrument_lightcurve"]["plan"]
    if first:
        print("  Plan of get_instrument_lightcurve on its next call:")
        print("\n".join("    " + line for line in first["text"].splitlines()))

    result = {
        "kind": "read",
        "scenario": scenario.name,
        "scenario_def": vars(scenario),
        "n_object": n_object,
        "database": dbname,
        "calls": cfg.calls,
        "fast_calls": cfg.fast_calls,
        "meta": run_metadata(),
        "server": server,
        "relation_sizes": sizes,
        "summary": summary,
        "runs": runs,
    }
    write_result(out_dir, "read", result)
    return result


def print_table(results):
    if len(results) < 2:
        return
    print("\n##### summary (median ms, calls before -> after the plan switch)")
    print(
        f"{'scenario':30s} {'n':>6s} {'instrument':>17s} {'frequency':>17s}  index MB"
    )
    for r in results:
        cells = []
        for name in FUNCTIONS:
            s = r["summary"][name]
            cells.append(f"{s['median_before_ms']:6.1f} -> {s['median_after_ms']:6.1f}")
        idx = sum(v for k, v in r["relation_sizes"].items() if k != "flux_measurements")
        print(
            f"{r['scenario']:30s} {r['n_object']:6d} {cells[0]:>17s} {cells[1]:>17s}"
            f"  {idx / 2**20:8.0f}"
        )


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("step", choices=["load", "test"])
    p.add_argument("--config", default=DEFAULT_SCENARIOS, help="scenarios TOML")
    p.add_argument("--scenario", nargs="+", help="only these scenarios")
    p.add_argument("--n-object", type=int, nargs="+", help="override [run].n_object")
    p.add_argument("--url", default=DEFAULT_URL, help="Postgres server (admin user)")
    p.add_argument("--out-dir", default=DEFAULT_OUT_DIR, help="write JSON results")
    args = p.parse_args()

    cfg = load_config(args.config)
    scenarios = cfg.pick(args.scenario)
    results = []
    for n in args.n_object or cfg.n_object:
        if args.step == "load":
            load(args.url, n, scenarios)
            continue
        print(f"\n########## n_object = {n} ##########")
        for scenario in scenarios:
            results.append(
                asyncio.run(test_scenario(args.url, scenario, cfg, n, args.out_dir))
            )
    print_table(results)


if __name__ == "__main__":
    main()
