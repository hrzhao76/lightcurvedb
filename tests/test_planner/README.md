# PostgreSQL planner test

This reproducer shows why lightcurve queries are about 10x slower on a 20x **smaller** PostgreSQL database, and compares possible fixes. It fills and queries the database with the original `lightcurvedb` functions.

It runs on a laptop with Docker, or as a Kubernetes Job on NERSC Spin (see [Run on NERSC Spin](#run-on-nersc-spin)).

## Background

The simulated data has 13 modules with 2 frequencies each (26 module-frequency pairs), and one measurement per day for a year. The number of rows in `flux_measurements` is `365 * 26 * n_obj`:

| `n_obj` | Rows |
|---|---|
| 100 | 949,000 |
| 2048 | 19,435,520 |

Two functions are tested:

```python
get_instrument_lightcurve(source_id: UUID, module: str, frequency: int, limit: int = 1000000)
get_frequency_lightcurve(source_id: UUID, frequency: int, limit: int = 1000000)
```

Both run a query of this form:

```sql
WHERE source_id = ...
  AND assignment IN (0, 2, 4)   -- catalog observations
  AND module = ...              -- only in get_instrument_lightcurve
  AND frequency = ...
ORDER BY time
LIMIT ...
```

The script only times the calls. The SQL comes from the repo:

```
measure()                                 <- this script: only times the call
  └─ lc.get_instrument_lightcurve(...)    <- repo: lightcurves.py
       └─ cur.execute(query, {...})       <- repo: the real SQL, sent by psycopg
```

## Results

`n_obj` = 100, PostgreSQL 18.7, current schema. Median time per call, before and after the 11th call on a connection (3 sources x 3 connections per scenario):

| Scenario | instrument, calls 1-10 | calls 11-16 | frequency, calls 1-10 | calls 11-16 |
|---|---|---|---|---|
| `baseline` (repo as it is now) | 3.7 ms | **41.4 ms** | 7.7 ms | **68.0 ms** |
| `force_custom_plan` | 3.7 ms | 3.7 ms | 7.8 ms | 7.5 ms |

The `n_obj` = 2048 results below were measured before main was merged into this branch, on the older schema (no `assignment` column). They have not been re-run on the current schema yet:

| | Function | Calls 1-10 | Calls 11-16 |
|---|---|---|---|
| **`n_obj` = 2048 (old schema)** | instrument | 5.5 ms | 5.3 ms |
| | frequency | 10.4 ms | 9.6 ms |

## Root cause

For `n_obj` = 100, PostgreSQL switches to a **generic plan** at the 11th call. A generic plan is made without knowing the value of `LIMIT`, so PostgreSQL assumes that only 10% of the matching rows are needed. This makes a full scan look cheaper than it is.

## Planner behavior

### Why the 11th call?

There are two counters of 5, one after the other:

| Calls | What happens |
|---|---|
| 1-5 | psycopg sends a normal query (`prepare_threshold = 5`) |
| 6-10 | psycopg prepares the query; PostgreSQL makes a custom plan each time |
| 11+ | PostgreSQL uses the generic plan if its estimated cost is lower |

Both counters are per connection, so the script sets the `AsyncConnectionPool` size to 1 to make every call use the same connection.

### What does the generic plan do?

For `n_obj` = 100, it walks through all 949,000 rows using `idx_flux_time`, in 3 parallel processes, and checks `source_id`, `module`, `frequency` and `assignment` row by row:

```
Limit  (cost=1000.45..4259.99 rows=12 width=156) (actual time=40.366..44.537 rows=365.00 loops=1)
  ->  Gather Merge  (cost=1000.45..34139.13 rows=122 width=156) (actual time=40.365..44.523 rows=365.00 loops=1)
        Workers Planned: 2
        ->  Parallel Index Scan Backward using idx_flux_time on flux_measurements  (cost=0.42..33125.03 rows=51 width=156) (actual time=0.209..26.682 rows=121.67 loops=3)
              Filter: ((source_id = $1) AND (module = $2) AND (frequency = $3) AND (assignment = ANY ('{0,2,4}'::bigint[])))
              Rows Removed by Filter: 316212
```

Each of the 3 processes discards about 316,000 rows; together they return 365. Plans are read from the innermost step outwards:

```
4. Aggregate                             pack the rows into arrays
    3. Limit                             stop once there are LIMIT rows
        2. Gather Merge                  merge the workers' rows in time order
            1. Parallel Index Scan       find the matching rows
```

### Why does it look cheap?

**1. PostgreSQL estimates 122 matching rows.** It divides the total by the number of distinct values in each column:

$$\frac{949{,}000}{100 \times 13 \times 6} = 121.67 \approx 122$$

The actual number is 365. PostgreSQL treats `module` and `frequency` as independent (13 x 6 = 78 pairs), but only 26 pairs exist.

**2. It assumes that only 12 of them are needed.** `LIMIT` is an unknown `$4`, so `count_est` is negative and a hard-coded 10% is used: 122 x 0.10 ≈ 12. From [`adjust_limit_rows_costs`](https://github.com/postgres/postgres/blob/0c9486b3236da3b55a8e1fd546d0ce32de55a41d/src/backend/optimizer/util/pathnode.c):

```c
if (count_est > 0)
    count_rows = (double) count_est;
else
    count_rows = clamp_row_est(input_rows * 0.10);
```

**3. It scales down the cost of the scan to match:**

$$1000.45 + (34139.13 - 1000.45) \times \frac{12}{122} = 4259.99$$

**4. The generic plan now looks cheaper than the custom plan:**

| Plan | Estimated total cost | Actual time |
|---|---|---|
| Generic | **4,260.45** | 44.7 ms |
| Custom (bitmap scan on `idx_flux_source_id`, then sort) | 14,500.02 | **3.1 ms** |

In reality, `LIMIT` is 1,000,000 and only 365 rows match, so the scan never stops early.

### Why is `n_obj` = 2048 not affected?

The cost of the full scan grows with the table, but each source still has 9,490 rows. Even after the 10% assumption, the full scan would cost about 81,000 (scaled from `n_obj` = 100), compared with 32,588 for the custom plan. PostgreSQL therefore avoids the full scan. (These numbers are from the old schema; see [Results](#results).)

## Fixes compared

Each fix is a scenario in [`scenarios.toml`](scenarios.toml), tested on the same frozen data. `n_obj` = 100, median ms per call:

| Scenario | What it changes | instrument, 1-10 → 11-16 | frequency, 1-10 → 11-16 | Index size | Daily write |
|---|---|---|---|---|---|
| `baseline` | nothing | 3.7 → **41.4** | 7.7 → **68.0** | 52 MB | 61 ms |
| `force_custom_plan` | `plan_cache_mode = force_custom_plan` | 3.7 → 3.7 | 7.8 → 7.5 | 52 MB | 61 ms |
| `no_prepare` | psycopg `prepare_threshold = None` | 3.7 → 3.7 | 7.7 → 7.5 | 52 MB | 61 ms |
| `idx_source_freq_time` | index `(source_id, frequency, time)` | 1.7 → 1.2 | 5.6 → 4.7 | 68 MB | 68 ms (+12%) |
| `idx_source_module_freq_time` | index `(source_id, module, frequency, time)` | 0.9 → 0.7 | 5.7 → **79.4** | 97 MB | 81 ms (+33%) |
| `both_new_indexes` | both indexes above | 0.9 → 0.7 | 6.2 → 4.7 | 113 MB | 86 ms (+41%) |
| `ext_stats_module_freq` | `CREATE STATISTICS` on `(module, frequency)` | 3.8 → **42.3** | 8.0 → **69.5** | 52 MB | 64 ms (+5%) |
| `analyze_only` | re-`ANALYZE` only (control for the row above) | 3.8 → **40.7** | 7.9 → **69.9** | 52 MB | 61 ms |

"Index size" is all indexes on `flux_measurements` (the table itself is 122 MB). "Daily write" is the median time to insert one day (2,600 rows, `json` mode) over 20 days.

What this shows:

- **`(source_id, frequency, time)` fixes both functions.** The generic plan still assumes 10%, but now it reads 2,920 rows of one source and frequency, already in time order, instead of the whole table.
- **`(source_id, module, frequency, time)` alone is not enough.** It speeds up `get_instrument_lightcurve`, but `get_frequency_lightcurve` has no `module` condition, so it can only use the `source_id` part, and the generic plan goes back to the full scan of `idx_flux_time`.
- **Extended statistics do not help.** They raise the estimate from 122 to 169 rows, but the cause is the 10% assumption for `LIMIT $4`, which they do not touch.
- **`force_custom_plan` and `no_prepare` fix it without a new index**, at the cost of planning every call (about 0.1 ms here).

The write times come from a laptop and are noisy, and they are measured right after the index was built, which overstates them. For `n_obj` = 2048, for replacing `idx_flux_source_id` with the new index, and for the steady-state cost (index grown day by day: 538 MB, about +1% write time), see [`RESULTS_local.md`](RESULTS_local.md).

## Files

| File | |
|---|---|
| `repro_slow_lightcurve.py` | `load`: fill and freeze the data; `test`: time the read functions for each scenario |
| `bench_write_index.py` | time daily writes for each scenario |
| `cold_cache.py` | time single calls with empty caches, and count the pages they read from disk |
| `scenarios.toml` | the scenarios, data sizes and call counts |
| `common.py` | shared code: scenarios, database names, result files |
| `summarize.py` | turn result JSON files into Markdown tables: `python summarize.py results/<run>/` |
| `compare_runs.py` | compare repeats of the same run, to see how much results move: `python compare_runs.py results/<run1> results/<run2> ...` |
| `RESULTS_local.md` | all scenarios at n = 100 and 2048 on a laptop, with findings |
| `Dockerfile`, `entrypoint.sh` | the benchmark image |
| `k8s/` | Kubernetes Job for NERSC Spin, see [`k8s/README.md`](k8s/README.md) |

## Run locally

```sh
uv venv
source .venv/bin/activate
uv pip install -e .        # install lightcurvedb, from the repo root

cd tests/test_planner

docker run -d --name lc_repro -e POSTGRES_PASSWORD=password \
  -p 127.0.0.1:5544:5432 -v lc_repro_data:/var/lib/postgresql postgres:18-alpine

python repro_slow_lightcurve.py load      # once; skips what already exists
python repro_slow_lightcurve.py test      # as often as you like; never changes the data
python bench_write_index.py               # writes into temporary copies only
```

Useful options:

```sh
python repro_slow_lightcurve.py test --scenario baseline idx_source_freq_time
python repro_slow_lightcurve.py load --n-object 2048        # ~12 min, ~3.5 GB per database
python repro_slow_lightcurve.py test --out-dir results/     # also write JSON
python bench_write_index.py --scenario baseline idx_source_freq_time --days 10
```

The server can also be set with `LCB_URL`, the scenarios file with `LCB_SCENARIOS` and the output folder with `LCB_OUT_DIR`.

### Cold cache

`test` warms the cache first, so it measures pages that are already in memory. `cold_cache.py` measures the opposite: before every timed call it empties Postgres's shared buffers (`pg_buffercache_evict_all()`) and the OS page cache. Scenarios are interleaved (one call of each in turn, in a rotating order), so a disk whose speed drifts affects all of them alike. It times call 1 on a new connection (custom plan) and call 11 (after 10 calls for another source; generic plan if the planner switches). For each call it records how many pages were read from outside shared buffers and how long that took (`pg_stat_get_backend_io`, `track_io_timing`). The page count does not depend on the machine; the time does.

The OS page cache needs one of these:

- `LCB_DROP_CACHE_CMD`, a command that empties it. With Docker on a laptop, use a privileged helper container:

  ```sh
  docker run -d --name lc_dropper --privileged --entrypoint sleep postgres:18-alpine infinity
  export LCB_DROP_CACHE_CMD="docker exec lc_dropper sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches'"
  python cold_cache.py --n-object 2048 --scenario baseline idx_source_freq_time --out-dir results/
  docker rm -f lc_dropper
  ```

- `LCB_PGDATA`, the server's data directory as this process sees it. Each file of the database is `posix_fadvise(DONTNEED)`ed (Linux only; the Kubernetes Job uses this).

Without either, it warns and keeps the OS cache. The result file records which way was used (`os_cache`).

On macOS the VM's disk is itself cached by macOS, outside the VM. So locally the page counts are right, but most "cold" reads still come from memory, at 2-5 µs per page instead of about 80 µs from the SSD.

### Databases

`load` creates these databases. Each one is frozen: autovacuum off, statistics fixed, read-only.

| Database | Contents |
|---|---|
| `lcb_n{N}_{data}` | the loaded data |
| `lcb_n{N}_{data}_{setup}` | a copy with one scenario's `setup_sql` applied |

`{data}` is a fingerprint of the repo's Postgres schema (`lightcurvedb/storage/postgres/schema.py`), so a schema change loads fresh data instead of testing an old table. `{setup}` is a fingerprint of the scenario's `setup_sql`, so editing a scenario rebuilds its copy. Old databases are not deleted automatically:

```sh
docker exec lc_repro psql -U postgres -c '\l lcb_*'
docker exec lc_repro psql -U postgres -c 'DROP DATABASE <name>'
```

### Adding a scenario

Add a `[[scenario]]` to `scenarios.toml`, then run `load` (builds its copy if it has `setup_sql`) and `test`:

```toml
[[scenario]]
name = "my_index"                      # unique; used on the command line
description = "What it tries"
setup_sql = ["CREATE INDEX ..."]       # run once on a copy of the data
analyze = false                        # true for CREATE STATISTICS
settings = { plan_cache_mode = "auto" }  # session settings, sent as -c name=value
prepare_threshold = 5                  # psycopg's; an int or "none"
at_load = false                        # true: setup_sql on the empty tables, then load
```

A scenario only gets `ANALYZE` after its `setup_sql` if `analyze = true`. Otherwise its copy keeps exactly the statistics of the original, so the only difference is the scenario's change.

With `at_load = true`, the scenario's database is loaded from scratch with `setup_sql` applied to the empty tables. It gets the same flux values in the same order (same seeds; only the generated UUIDs differ), and its new indexes grow day by day like the repo's own, instead of being built in one go with full pages. Use it to measure the write cost and size of an index in steady state. It costs a full load (about 12 min for `n_obj` = 2048).

### Result files

With `--out-dir`, `test` writes one `read_n{N}_{scenario}_{time}.json` per scenario, `cold_cache.py` one `cold_n{N}_{scenario}_{time}.json`, and `bench_write_index.py` one `write_n{N}_..._{time}.json`. They contain:

- every call's time, per source and per connection
- generic and custom plan counts
- the plan of the next call, as text and JSON
- table and index sizes
- the PostgreSQL version and planner settings
- the git commit, image and node

## Run in Docker

The image holds lightcurvedb and these scripts, but not PostgreSQL. Build it from the repo root:

```sh
docker build -f tests/test_planner/Dockerfile \
    --build-arg GIT_SHA=$(git rev-parse --short HEAD) -t lcdb-planner-bench .
```

Run it in the network of the `lc_repro` container, as in a Kubernetes pod:

```sh
docker run --rm --network container:lc_repro \
  -e LCB_URL=postgresql://postgres:password@127.0.0.1:5432/postgres \
  -v $PWD/results:/results lcdb-planner-bench
```

By default it runs `load`, `test`, `write` and `cold`, and puts everything for the run in `results/<run id>/`. To run fewer steps, give them as arguments (`... lcdb-planner-bench test`) or set `LCB_STEPS`. To select scenarios or data sizes, set `LCB_SCENARIO` or `LCB_N_OBJECT` (space-separated). All variables are listed at the top of `entrypoint.sh`.

## Run on NERSC Spin

See [`k8s/README.md`](k8s/README.md). In short:

```sh
export NS=<your Spin namespace>
export RUN_UID=<your NERSC uid> RUN_GID=<your NERSC gid>   # Spin accepts only your own ids
export IMAGE=registry.nersc.gov/<project>/lcdb-planner-bench:$(git rev-parse --short HEAD)
docker build --platform linux/amd64 -f tests/test_planner/Dockerfile \
    --build-arg GIT_SHA=$(git rev-parse --short HEAD) -t $IMAGE .
docker push $IMAGE
kubectl -n $NS apply -f tests/test_planner/k8s/pvc.yaml     # once
LCB_N_OBJECT=100 LCB_STEPS="load test" tests/test_planner/k8s/submit.sh   # smoke test
```

That guide also covers which scenarios to run at n=2048 (all 10 do not fit on the
pod's disk) and how many repeats are needed.

## Clean up

```sh
docker rm -f lc_repro
docker volume rm lc_repro_data
```
