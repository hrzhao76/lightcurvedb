"""
Cold cache: how fast is a lightcurve when none of its pages are in memory?

repro_slow_lightcurve.py `test` warms the cache first, so it times CPU work on
pages already in memory. Here every timed call starts with empty caches:

    python cold_cache.py --n-object 2048 --scenario baseline idx_source_freq_time

Each sample is one call of a repo function for a source, timed after emptying
Postgres's shared buffers and (if configured) the OS page cache, in two cases:

    first   call 1 on a new connection: always a custom plan
    11th    call 11, after 10 calls for another source on the same connection:
            the generic plan, if the planner switched to it

Besides the time it records how many pages the call read from outside shared
buffers and how long those reads took: the server-wide pg_stat_io counters of
client backends and parallel workers, before and after the call. So nothing
else may use the server meanwhile. The page count does not depend on the
machine; the time does.

Scenarios are interleaved (see cold_all), so a disk whose speed drifts over
minutes slows them all alike. Each record keeps its start time (`t_s`).

The OS page cache is emptied with LCB_DROP_CACHE_CMD or LCB_PGDATA (see
CacheDropper in common.py). Without either, pages may still come from the OS
cache; the result file records which way was used (`os_cache`).

Needs a superuser connection (pg_buffercache, track_io_timing) and the `load`
step of repro_slow_lightcurve.py. [run].cold_samples sets the samples per case.
"""

import argparse
import asyncio
import statistics
import time

import psycopg
from common import (
    DEFAULT_OUT_DIR,
    DEFAULT_SCENARIOS,
    DEFAULT_URL,
    CacheDropper,
    Scenario,
    db_url,
    load_config,
    one_connection,
    run_metadata,
    server_info,
    write_result,
)
from repro_slow_lightcurve import FUNCTIONS, prepared

from lightcurvedb.storage.postgres.flux import PostgresFluxMeasurementStorage
from lightcurvedb.storage.postgres.lightcurves import PostgresLightcurveProvider

CASES = {"first": 0, "11th": 10}  # calls on another source before the timed one


async def flush(pool) -> None:
    """Make the connection publish its I/O counters (it does so when idle, at
    most once a second, unless forced). Parallel workers publish on exit."""
    async with pool.connection() as conn:
        await conn.execute("SELECT pg_stat_force_next_flush()")
    # The transaction above has ended: the backend went idle and flushed


async def sample(url_db, dbname, scenario, fn, warm_calls, warm_sid, cold_sid, dropper):
    kwargs = scenario.connect_kwargs()
    kwargs["options"] = (kwargs.get("options", "") + " -c track_io_timing=on").strip()
    async with one_connection(url_db, **kwargs) as pool:
        lc = PostgresLightcurveProvider(PostgresFluxMeasurementStorage(pool))
        for _ in range(warm_calls):
            await fn["call"](lc, warm_sid)
        async with pool.connection() as conn:
            plans0 = await prepared(conn)
        await flush(pool)  # counters of the warm-up calls
        dropper.drop(dbname)
        io0 = dropper.io()
        t0 = time.perf_counter()
        await fn["call"](lc, cold_sid)
        ms = (time.perf_counter() - t0) * 1000
        await flush(pool)
        io1 = dropper.io()
        async with pool.connection() as conn:
            plans1 = await prepared(conn)
    generic = sum(g - plans0.get(k, (0, 0))[0] for k, (g, _) in plans1.items())
    reads, read_ms, hits = (b - a for a, b in zip(io0, io1))
    return {
        "source_id": cold_sid,
        "ms": ms,
        "reads": reads,
        "read_ms": read_ms,
        "hits": hits,
        "plan": "generic" if generic > 0 else "custom",
    }


def open_scenario(url, scenario: Scenario, n_object, samples):
    """Database, (warm-up, timed) source pairs and server settings."""
    dbname = scenario.db(n_object)
    url_db = db_url(url, dbname)
    try:
        with psycopg.connect(url_db) as conn:
            sids = [
                r[0]
                for r in conn.execute(
                    "SELECT source_id FROM sources ORDER BY name LIMIT %s",
                    (2 * samples,),
                ).fetchall()
            ]
            server = server_info(conn)
    except psycopg.OperationalError as e:
        raise SystemExit(f"Cannot open {dbname}. Run `load` first.\n{e}")
    if len(sids) < 2 * samples:
        raise SystemExit(f"{dbname} has {len(sids)} sources; need {2 * samples}")
    pairs = list(zip(sids[::2], sids[1::2]))  # (warm-up source, timed source)
    return {"dbname": dbname, "url": url_db, "pairs": pairs, "server": server}


def summarize(recs):
    return {
        "median_ms": statistics.median(r["ms"] for r in recs),
        "median_reads": statistics.median(r["reads"] for r in recs),
        "median_read_ms": statistics.median(r["read_ms"] for r in recs),
        "generic_plans": sum(r["plan"] == "generic" for r in recs),
        "samples": len(recs),
    }


async def cold_all(url, scenarios: list[Scenario], n_object, samples, dropper, out_dir):
    """All scenarios, interleaved: for each sample, function and case, one call
    per scenario, in an order that rotates. The disk's speed drifts over
    minutes; this way the drift hits every scenario alike instead of looking
    like a difference between scenarios run one after the other."""
    dbs = {s.name: open_scenario(url, s, n_object, samples) for s in scenarios}
    # Those connections publish their counters as they exit: let them finish
    time.sleep(0.5)
    print(f"OS cache: {dropper.os_cache}; {len(scenarios)} scenarios interleaved")
    for s in scenarios:
        print(f"  {s.name:30s} [{dbs[s.name]['dbname']}]")

    runs = {s.name: {} for s in scenarios}
    t_start = time.perf_counter()
    for i in range(samples):
        block = 0
        for name, fn in FUNCTIONS.items():
            for case, warm_calls in CASES.items():
                # Shift by one each sample, so every scenario takes every
                # position in each function and case
                k = (i + block) % len(scenarios)
                order = scenarios[k:] + scenarios[:k]
                block += 1
                for pos, s in enumerate(order):
                    db = dbs[s.name]
                    w, c = db["pairs"][i]
                    t = time.perf_counter() - t_start
                    rec = await sample(
                        db["url"], db["dbname"], s, fn, warm_calls, w, c, dropper
                    )
                    rec.update(sample_no=i, position=pos, t_s=round(t, 1))
                    runs[s.name].setdefault(f"{name}/{case}", []).append(rec)
        print(f"  sample {i + 1}/{samples} done, {time.perf_counter() - t_start:.0f} s",
              flush=True)  # fmt: skip

    for s in scenarios:
        summary = {}
        print(f"\n=== {s.name}  [{dbs[s.name]['dbname']}]")
        for key, recs in runs[s.name].items():
            name, case = key.split("/")
            sm = summary.setdefault(name, {})[case] = summarize(recs)
            per_read = (
                sm["median_read_ms"] / sm["median_reads"] if sm["median_reads"] else 0
            )
            print(
                f"  {name:27s} {case:>5s}: {sm['median_ms']:8.1f} ms"
                f" | {sm['median_reads']:7.0f} pages read in {sm['median_read_ms']:7.1f} ms"
                f" ({per_read * 1000:5.1f} us/page)"
                f" | {sm['generic_plans']}/{len(recs)} generic",
                flush=True,
            )
        write_result(out_dir, "cold", {
            "kind": "cold",
            "scenario": s.name,
            "scenario_def": vars(s),
            "n_object": n_object,
            "database": dbs[s.name]["dbname"],
            "os_cache": dropper.os_cache,
            "interleaved_with": [x.name for x in scenarios],
            "meta": run_metadata(),
            "server": dbs[s.name]["server"],
            "summary": summary,
            "runs": runs[s.name],
        })  # fmt: skip


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--config", default=DEFAULT_SCENARIOS, help="scenarios TOML")
    p.add_argument("--scenario", nargs="+", help="only these scenarios")
    p.add_argument("--n-object", type=int, nargs="+", help="override [run].n_object")
    p.add_argument("--samples", type=int, help="default: [run].cold_samples")
    p.add_argument("--url", default=DEFAULT_URL, help="Postgres server (superuser)")
    p.add_argument("--out-dir", default=DEFAULT_OUT_DIR, help="write JSON results")
    args = p.parse_args()

    cfg = load_config(args.config)
    dropper = CacheDropper(args.url)
    if dropper.os_cache == "kept":
        print(
            "WARNING: OS page cache not emptied (set LCB_DROP_CACHE_CMD or LCB_PGDATA)"
        )
    try:
        for n in args.n_object or cfg.n_object:
            print(f"\n########## n_object = {n} ##########")
            asyncio.run(
                cold_all(
                    args.url, cfg.pick(args.scenario), n,
                    args.samples or cfg.cold_samples, dropper, args.out_dir,
                )
            )  # fmt: skip
    finally:
        dropper.close()


if __name__ == "__main__":
    main()
