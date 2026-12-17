# Planner scenarios: local results, n_object = 100 and 2048

All 10 scenarios of [`scenarios.toml`](scenarios.toml), run on 2026-12-15 on a laptop, in two runs: the first 8 scenarios, then a [follow-up](#follow-up-replacing-idx_flux_source_id-and-steady-state) with `replace_source_id_idx` and `idx_source_freq_time_at_load`. Runs 3 and 4 (2026-12-16) repeat 6 of them to measure the [run-to-run spread](#run-to-run-spread-runs-3-and-4). A [cold-cache](#cold-cache-cold_cachepy) run (2026-12-17) counts the pages read from disk. See [`README.md`](README.md) for what is measured and why.

| | |
|---|---|
| Machine | Apple M2 Max, 64 GB; OrbStack VM with 12 CPU, 16 GB |
| PostgreSQL | 18.7 (`postgres:18-alpine`), default settings: `shared_buffers` 128 MB, `work_mem` 4 MB, `max_parallel_workers_per_gather` 2, `plan_cache_mode` auto |
| Code | git `3086eef` + this branch's uncommitted changes; data fingerprint `e8f7f8a9` (current schema, with `assignment`) |
| Reads | 16 calls per function per connection; 3 sources x 3 connections per scenario; median ms per call |
| Writes | 20 new days into a copy of each scenario's database, `json` insert mode, same rows into every copy |
| Run time | run 1: 26 min (load of n = 2048: 690 s); run 2: 22 min (load of n = 2048 with the index present: 807 s); runs 3 and 4: 7 min each (no load) |
| Raw results | run 1: `results/local/run1/`; run 2: `results/local/run2/`; runs 3 and 4: `results/local/run3/`, `run4/` (JSON per scenario, `run.log`); spread: `results/local/spread.md`; cold cache: `results/local/cold1/` |

## Summary

Median ms per call from the 11th call on, when the generic plan can take over. "Index MB" is all indexes on `flux_measurements`. "Write" is the median time to insert one day, compared with `baseline`.

| Scenario | n = 100 instrument | n = 100 frequency | n = 2048 instrument | n = 2048 frequency | n = 2048 index MB | n = 2048 write |
|---|---:|---:|---:|---:|---:|---:|
| `baseline` | **41.6** | **72.8** | 6.3 | 10.3 | 990 | 2.8 s |
| `force_custom_plan` | 4.7 | 9.1 | 5.5 | 9.6 | 990 | same |
| `no_prepare` | 4.6 | 9.4 | 5.3 | 10.0 | 990 | same |
| `idx_source_freq_time` | 1.7 | 5.5 | 1.9 | 5.4 | 1,317 (+327) | +28% (run 1: +53%)* |
| `replace_source_id_idx` (run 2) | 2.0 | 5.8 | 2.0 | 5.7 | 1,189 (+199) | +19%* |
| `idx_source_freq_time_at_load` (run 2) | 1.9 | 5.3 | 2.0 | 5.6 | 1,542 (+552) | **+1%** |
| `idx_source_module_freq_time` | 1.5 | **81.9** | 1.1 | 6.8 | 1,912 (+922) | 6.5 s (+131%)* |
| `both_new_indexes` | 1.1 | 5.4 | 1.2 | 5.9 | 2,239 (+1,249) | 8.1 s (+189%)* |
| `ext_stats_module_freq` | **41.5** | **72.9** | 5.3 | 11.1 | 990 | 3.1 s (+10%) |
| `analyze_only` | **41.3** | **74.4** | 5.3 | 10.2 | 990 | 2.9 s (+3%) |

\* Overestimated: the index was just built, see [Write cost of a new index](#write-cost-of-a-new-index). Run 1 compared 8 copies at once and gave higher write costs than runs 2-4, which compared 4 (see [spread](#run-to-run-spread-runs-3-and-4)); the run 1 write costs of the 4-column indexes are probably too high as well. Rows from runs 2-4 are compared with the `baseline` of the same run (3.1-3.2 s).

## Findings

**1. The slowdown is reproduced on the current schema, only at n = 100.** From the 11th call, `baseline` is 8.9x slower for `get_instrument_lightcurve` (4.7 → 41.6 ms) and 6.6x for `get_frequency_lightcurve` (11.1 → 72.8 ms). The generic plan scans all 949,000 rows backwards through `idx_flux_time`. At n = 2048 nothing gets slower. `get_frequency_lightcurve` does switch to a generic plan there (54 generic plans), but that plan is the same bitmap scan on `idx_flux_source_id` as the custom one, reading 9,490 rows.

**2. Turning off generic plans fixes it at no cost in space or writes.** `force_custom_plan` and `no_prepare` give the same times before and after the 11th call, at both sizes. They do not make anything faster than the custom plan already was: 5.5 / 9.6 ms at n = 2048.

**3. `(source_id, frequency, time)` fixes both functions and makes them faster at both sizes.** Even with the generic plan, it reads only the 2,920 rows of one source and frequency, already in time order, and then stops. Reads take the same time at both sizes. At n = 2048 they are 3.3x faster for instrument (6.3 → 1.9 ms) and 1.9x for frequency (10.3 → 5.4 ms) than `baseline`. The cost: when the index grows day by day as it would in production, it takes 538 MB at n = 2048 (+54% of index space, +15% of table plus indexes), and daily writes are about as fast as without it ([follow-up](#follow-up-replacing-idx_flux_source_id-and-steady-state)).

**4. `(source_id, module, frequency, time)` alone is not enough.** It is the best index for `get_instrument_lightcurve` (365 rows read). But `get_frequency_lightcurve` has no `module` condition, so it can only use the `source_id` prefix, and at n = 100 the generic plan goes back to the full backward scan (81.9 ms). Because of the `text` column it is also large: 922 MB at n = 2048, 2.8x the 3-column index. Together with the 3-column index (`both_new_indexes`), instrument goes from 1.9 to 1.2 ms. That costs a further 922 MB and much slower writes.

**5. Extended statistics do not help.** `CREATE STATISTICS` on `(module, frequency)` raises the row estimate from 122 to 169, but the cause is the 10% assumption for an unknown `LIMIT $4`, which statistics do not touch. `analyze_only` behaves the same, so re-analyzing changes nothing either.

## Write cost of a new index

During the write test the table got 5.5% more rows (20 x 53,248). The existing indexes grew by about as much, but the new indexes grew much more:

| Index (n = 2048) | Before | After 20 days | Growth |
|---|---:|---:|---:|
| `flux_measurements_pkey` | 741 MB | 796 MB | +7% |
| `idx_flux_time` | 121 MB | 128 MB | +6% |
| `idx_flux_source_id` | 129 MB | 129 MB | +0% (deduplicated) |
| `idx_flux_source_freq_time` (new) | 327 MB | 423 MB | **+29%** |
| `idx_flux_source_module_freq_time` (new) | 922 MB | 1,345 MB | **+46%** |

The existing indexes grew day by day while the data was loaded. The new ones were built in one `CREATE INDEX`, which fills every leaf page to 90%. The first new rows for each source therefore split almost every page they land in. This splitting burst happens once, right after the index is built. So these 20 days overestimate the long-run write cost of a new index (+28% at n = 2048 for `idx_source_freq_time` in runs 2-4; +53% in run 1), and underestimate its long-run size. The follow-up below measures both in steady state.

## Follow-up: replacing `idx_flux_source_id` and steady state

Run 2 compared four scenarios at both sizes, all in the same run:

- `baseline`
- `idx_source_freq_time`: the new index, built on the loaded data
- `replace_source_id_idx`: the same, then `DROP INDEX idx_flux_source_id`
- `idx_source_freq_time_at_load`: the new index created on the empty table before the 365 days were loaded, so it grew day by day like the repo's own indexes. Same flux values in the same order; only the generated UUIDs differ.

| n = 2048 | instrument 11+ | frequency 11+ | new index | all indexes | write, median | write vs `baseline` | new index growth in 20 days |
|---|---:|---:|---:|---:|---:|---:|---:|
| `baseline` | 5.0 ms | 10.1 ms | - | 990 MB | 3,153 ms | - | - |
| `idx_source_freq_time` | 2.1 ms | 5.9 ms | 327 MB | 1,317 MB | 4,036 ms | +28% | +29% |
| `replace_source_id_idx` | 2.0 ms | 5.7 ms | 327 MB | 1,189 MB | 3,745 ms | +19% | +29% |
| `idx_source_freq_time_at_load` | 2.0 ms | 5.6 ms | **538 MB** | 1,542 MB | **3,180 ms** | **+1%** | **+8%** |

At n = 100: writes +7%, +1% and +4%; reads 1.9-2.0 ms (instrument) and 5.3-5.8 ms (frequency) for all three index scenarios.

**6. Dropping `idx_flux_source_id` costs no read speed.** `replace_source_id_idx` reads exactly like `idx_source_freq_time`, at both sizes. The repo's other queries on `source_id` alone (`get_all_for_source`, `get_frequencies_for_source`, `get_module_frequency_pairs_for_source`, the unassigned `get_for_source`) can use the leading `source_id` of the new index. It saves the 129 MB of `idx_flux_source_id` and one index to update on every insert (+19% instead of +28% on a freshly built index).

**7. In steady state the new index costs space, not write time.** Grown day by day, it is 538 MB instead of the 327 MB of a fresh `CREATE INDEX` (1.65x: its pages are not packed). Its 20-day growth (+8%) matches the data (+5.5%) and the other indexes (+6-7%). Daily writes took 3,180 ms against 3,153 ms for `baseline` (+1%, within the noise). The +28% measured on a freshly built index is the one-off splitting burst. The full 365-day load did take 807 s with the index against 690 s without (+17%), but those two loads ran in separate runs, about 35 minutes apart. The +1% compares the two databases day by day in the same run, so it is the better measure.

Two things this run did not measure directly:

- The steady-state cost of `replace_source_id_idx` was not measured. It should be the `at_load` result minus `idx_flux_source_id`: about +409 MB (538 − 129) and no slower writes.
- The write times include building the JSON payload in Python, which is the same for every scenario. The database's own share of the extra cost is therefore somewhat larger than these percentages.

## Run-to-run spread (runs 3 and 4)

Runs 3 and 4 repeated `baseline`, `force_custom_plan`, `no_prepare`, `idx_source_freq_time`, `replace_source_id_idx` and `idx_source_freq_time_at_load` on the same databases (no reload), one after the other, with the test and write steps. Full tables: `results/local/spread.md`, from `python compare_runs.py results/local/run1 ... run4`.

| | run 1 | run 2 | run 3 | run 4 | spread |
|---|---:|---:|---:|---:|---:|
| n = 100 `baseline` instrument, ms | 41.6 | 40.2 | 42.7 | 41.3 | 6% |
| n = 100 `baseline` frequency, ms | 72.8 | 71.1 | 73.5 | 72.2 | 3% |
| n = 100 `force_custom_plan` / `baseline`, instrument | 0.11x | - | 0.10x | 0.11x | |
| n = 2048 `baseline` instrument, ms | 6.3 | 5.0 | 5.8 | 5.0 | 25% |
| n = 2048 `idx_source_freq_time` instrument, ms | 1.9 | 2.1 | 1.6 | 1.6 | 34% |
| n = 2048 `replace_source_id_idx` instrument, ms | - | 2.0 | 1.7 | 2.0 | 19% |
| n = 2048 `idx_source_freq_time_at_load` instrument, ms | - | 2.0 | 1.5 | 1.8 | 28% |
| n = 2048 `idx_source_freq_time` / `baseline`, instrument | 0.31x | 0.42x | 0.27x | 0.31x | |
| n = 2048 `idx_source_freq_time` / `baseline`, frequency | 0.52x | 0.59x | 0.48x | 0.53x | |
| n = 2048 `baseline` write, ms per day | 2,814 | 3,153 | 3,120 | 3,077 | 12% |
| n = 2048 `idx_source_freq_time` write | +53% | +28% | +28% | +28% | |
| n = 2048 `replace_source_id_idx` write | - | +19% | +26% | +23% | |
| n = 2048 `idx_source_freq_time_at_load` write | - | +1% | +0% | +6% | |

**8. Every conclusion above holds in all four runs; the finer differences do not.**
- The large effects are stable. The n = 100 slowdown moves by 3-6% between runs, and every fix gives 0.04-0.15x of `baseline` every time.
- Times of 1.5-2 ms move by 20-35% between runs. Between the three index scenarios, the order changes from run to run, so they read equally fast within the noise. The speedup over `baseline` at n = 2048 is 2.4-3.8x for instrument and 1.7-2.2x for frequency, rather than one number.
- Writes on a freshly built index: +28% in all of runs 2-4. Replacing `idx_flux_source_id`: +19% to +26%. Grown at load: 0% to +6%.
- Run 1 is the outlier for writes (+53%, and a faster `baseline`). It wrote into 8 copies at once (about 31 GB at n = 2048, more than the VM's 16 GB), runs 2-4 into 4 (about 15 GB). Most likely the copies no longer fit in the page cache together. So compare write costs only between runs with the same set of scenarios.
- At n = 100 the write costs are within about ±5% of each other, which is the noise there.

## Cold cache (`cold_cache.py`)

Run on 2026-12-17 on the same databases (`results/local/cold1/`). Before every timed call, the shared buffers and the VM's page cache were emptied. Medians of 5 calls, each for a different source. "Pages" counts the 8 kB pages read from outside shared buffers, parallel workers included.

| Pages read | n = 100 call 1 | n = 100 call 11 | n = 2048 call 1 | n = 2048 call 11 |
|---|---:|---:|---:|---:|
| `baseline` instrument | 4,066 | **16,738** (generic) | 9,212 | 9,090 |
| `baseline` frequency | 4,065 | **16,655** (generic) | 9,211 | 9,090 (generic) |
| `force_custom_plan`, `no_prepare` | 3,944-4,066 | 3,944 | 9,211-9,212 | 9,090 |
| `idx_source_freq_time` and both variants | 2,404-2,409 | 2,701-2,704 | 3,023-3,025 | 2,919-2,921 |

**9. On a cold cache, the cost is pages, and the new index reads 3x fewer.**
- A source's rows were written one day at a time, so they lie on separate pages. Without the new index, a lightcurve reads every page holding any of the source's rows, for all its frequencies: about 9,200 pages at n = 2048.
- With `(source_id, frequency, time)`, it reads only the pages of the rows it returns: about 3,000 (2,920 rows), 3x fewer. The three index variants read the same.
- At n = 100 the generic plan of `baseline` reads 4x the pages of the custom plan (16,700 vs 4,000).

The times are not meaningful here. macOS caches the VM's disk in its own memory, so "cold" pages took 2-5 µs each, almost as fast as warm ones. The one cold read from the SSD measured before this run took about 115 µs per page (9,370 pages in 1,080 ms). At that speed, an n = 2048 lightcurve would take about 1 s without the new index and about 0.35 s with it. Spin should measure this directly (see `k8s/README.md`).

Fewer than one page per row is only possible if the table is stored in source order (e.g. `CLUSTER` on the new index), which no scenario tests yet.

## Follow-up: new index with generic plans off (`replace_idx_custom_plan`)

The first Spin run showed that on a cold cache the generic plan of the new index, a plain Index Scan, reads its pages one at a time, while the custom plan, a Bitmap Heap Scan, lets PostgreSQL 18 prefetch them (`RESULTS_spin.md`, finding 5). `replace_idx_custom_plan` is `replace_source_id_idx` with `plan_cache_mode = force_custom_plan`. Run on 2026-12-17 with `baseline`, `force_custom_plan` and `replace_source_id_idx`, warm and cold (15 samples, scenarios interleaved; `results/local/cold2/`).

| n = 2048 | warm instrument 11+ | warm frequency 11+ | cold call 11 instrument | cold call 11 frequency | pages (cold call 11) |
|---|---:|---:|---:|---:|---:|
| `baseline` | 5.0 ms | 10.1 ms | 28.7 ms | 35.2 ms | 9,112 |
| `force_custom_plan` | 5.0 | 9.7 | 32.0 | 34.7 | 9,112 |
| `replace_source_id_idx` (generic Index Scan) | **1.6** | **5.3** | 23.0 | 27.5 | 2,920 |
| `replace_idx_custom_plan` (Bitmap Heap Scan) | 2.4 | 6.3 | **14.4** | **19.8** | 2,899 |

**10. With the new index, keeping custom plans costs about 1 ms warm and saves read time cold.** Warm, the bitmap scan plus sort is 0.8-1.0 ms slower than the generic plan's Index Scan. Cold, it reads the same pages in under half the read time (8.4 vs 19.5 ms for instrument), even here where "cold" pages come from the Mac's memory at 2-4 µs each. On Spin, at 0.1-0.4 ms per page, the gap should be several hundred ms (first Spin run: 0.32-0.62 s for the bitmap scan of call 1 against 0.87-1.01 s for the generic Index Scan of call 11). To be confirmed by the Spin follow-up.

The first attempt of this run had a bug: the cold step's rotation gave every function and case the same scenario order in every sample, so `baseline` always read each new source first, from the SSD, and `force_custom_plan` then found the same pages in the Mac's cache. Fixed (the order now shifts by one each sample) and rerun; the numbers above are from the rerun.

## Recommendation

1. **Fix the slowdown now with no schema change.** Turn off generic plans for the lightcurve queries, with one of:
   - `plan_cache_mode=force_custom_plan` in the pool's connection options
   - `ALTER ROLE ... SET plan_cache_mode = force_custom_plan`
   - `prepare_threshold=None` in psycopg
   
   This costs one plan per call, about 0.1 ms here.
2. **For faster reads too, replace `idx_flux_source_id` with `(source_id, frequency, time)`.** It makes `get_instrument_lightcurve` 2.4-3.8x and `get_frequency_lightcurve` 1.7-2.2x faster at n = 2048 (range over four runs) and immune to the generic plan. In steady state it costs about +400 MB per 19 million rows (+12% of table plus indexes), and 0-6% of write time. Do not add the 4-column index, alone or with it.
3. **Next:**
   - Confirm on Spin, including cold-cache times, which a laptop cannot measure. That gives 2 CPU and 4 GiB for Postgres, instead of a laptop whose 16 GB VM keeps every page a test touches in memory once it has been read. Here every fast plan was served from `shared_buffers` alone (`Buffers: shared hit`, no reads). Only the full scans at n = 100 touched about 21,000 blocks (166 MB, more than the 128 MB of `shared_buffers`) and read 3,000 to 9,000 of them from the OS page cache.
   - If the decision depends on it, measure `replace_source_id_idx` with `at_load = true`.
   - The binned lightcurve queries (`source_id`, `module`, `frequency` and a time range) should also benefit from the new index. They are not timed here.

## Caveats

- One laptop. See [run-to-run spread](#run-to-run-spread-runs-3-and-4): large effects repeat, differences under about 30% between fast scenarios do not. The write times also vary from day to day (`baseline` at n = 2048: 2.3 to 4.4 s). Compare scenarios only within a run.
- Warm cache. The data is stored on disk, but each scenario's queries are warmed up first, so the timed calls read pages that are already in `shared_buffers` or in the VM's page cache. Cold reads are much slower. One `baseline` query at n = 2048 (one source, frequency 90) took 1,100 ms with an empty cache, almost all of it reading 9,370 pages from disk: a source's rows are spread over one page per day and instrument. The same query then took 6.6 ms. Cold reads would favour the indexes that read fewer pages even more; this is not measured here.
- Simulated data: one row per source, instrument and day, all `assignment = 0`. Real data with an uneven number of rows per source can change the planner's estimates.

---

The tables below are generated by `python summarize.py results/local/run1` (run 1) and `python summarize.py results/local/run2` (run 2).

# Run 1

## n_object = 100

PostgreSQL 18.7 on aarch64-unknown-linux-musl. 16 calls per function per connection, 9 connections (sources x repeats) per scenario; median ms per call. Table: 122 MB. **Bold**: more than 2x slower after the switch.

### Reads

| Scenario | instrument 1-10 | instrument 11+ | frequency 1-10 | frequency 11+ | generic plans | plan of call 11+ (instrument / frequency) | rows read (instr / freq) |
|---|---:|---:|---:|---:|---|---|---|
| `baseline` | 4.7 | **41.6** | 11.1 | **72.8** | 54 / 54 | Parallel Index Scan Backward on `idx_flux_time` / Index Scan Backward on `idx_flux_time` | 949,001 / 949,000 |
| `force_custom_plan` | 4.7 | 4.7 | 9.5 | 9.1 | 0 / 0 | Bitmap on `idx_flux_source_id` / Bitmap on `idx_flux_source_id` | 9,490 / 9,490 |
| `no_prepare` | 4.7 | 4.6 | 10.3 | 9.4 | 0 / 0 | not prepared / not prepared | - / - |
| `idx_source_freq_time` | 2.4 | 1.7 | 6.8 | 5.5 | 54 / 54 | Index Scan on `idx_flux_source_freq_time` / Index Scan on `idx_flux_source_freq_time` | 2,920 / 2,920 |
| `idx_source_module_freq_time` | 1.7 | 1.5 | 6.7 | **81.9** | 54 / 54 | Index Scan on `idx_flux_source_module_freq_time` / Index Scan Backward on `idx_flux_time` | 365 / 949,000 |
| `both_new_indexes` | 1.4 | 1.1 | 6.7 | 5.4 | 54 / 54 | Index Scan on `idx_flux_source_module_freq_time` / Index Scan on `idx_flux_source_freq_time` | 365 / 2,920 |
| `ext_stats_module_freq` | 4.7 | **41.5** | 11.0 | **72.9** | 54 / 54 | Parallel Index Scan Backward on `idx_flux_time` / Index Scan Backward on `idx_flux_time` | 949,001 / 949,000 |
| `analyze_only` | 4.8 | **41.3** | 11.4 | **74.4** | 54 / 54 | Parallel Index Scan Backward on `idx_flux_time` / Index Scan Backward on `idx_flux_time` | 949,001 / 949,000 |

### Sizes

| Scenario | table MB | `flux_measurements_pkey` | `idx_flux_source_freq_time` | `idx_flux_source_id` | `idx_flux_source_module_freq_time` | `idx_flux_time` | all indexes MB |
|---|---:|---:|---:|---:|---:|---:|---:|
| `baseline` | 122 | 37 |  | 6 |  | 9 | 52 |
| `force_custom_plan` | 122 | 37 |  | 6 |  | 9 | 52 |
| `no_prepare` | 122 | 37 |  | 6 |  | 9 | 52 |
| `idx_source_freq_time` | 122 | 37 | 16 | 6 |  | 9 | 68 |
| `idx_source_module_freq_time` | 122 | 37 |  | 6 | 45 | 9 | 97 |
| `both_new_indexes` | 122 | 37 | 16 | 6 | 45 | 9 | 113 |
| `ext_stats_module_freq` | 122 | 37 |  | 6 |  | 9 | 52 |
| `analyze_only` | 122 | 37 |  | 6 |  | 9 | 52 |

### Daily writes

20 days, mode `json`. Same rows into every copy each day.

| Scenario | median ms/day | vs `baseline` | min | max | all indexes after, MB |
|---|---:|---:|---:|---:|---:|
| `baseline` | 71 | +0% | 60 | 88 | 53 |
| `idx_source_freq_time` | 77 | +9% | 69 | 100 | 74 |
| `idx_source_module_freq_time` | 87 | +23% | 76 | 217 | 119 |
| `both_new_indexes` | 95 | +35% | 75 | 257 | 139 |
| `ext_stats_module_freq` | 69 | -2% | 62 | 91 | 53 |
| `analyze_only` | 69 | -2% | 60 | 105 | 53 |

## n_object = 2048

PostgreSQL 18.7 on aarch64-unknown-linux-musl. 16 calls per function per connection, 9 connections (sources x repeats) per scenario; median ms per call. Table: 2,489 MB. **Bold**: more than 2x slower after the switch.

### Reads

| Scenario | instrument 1-10 | instrument 11+ | frequency 1-10 | frequency 11+ | generic plans | plan of call 11+ (instrument / frequency) | rows read (instr / freq) |
|---|---:|---:|---:|---:|---|---|---|
| `baseline` | 7.6 | 6.3 | 13.0 | 10.3 | 0 / 54 | Bitmap on `idx_flux_source_id` / Bitmap on `idx_flux_source_id` | 9,490 / 9,490 |
| `force_custom_plan` | 6.1 | 5.5 | 10.9 | 9.6 | 0 / 0 | Bitmap on `idx_flux_source_id` / Bitmap on `idx_flux_source_id` | 9,490 / 9,490 |
| `no_prepare` | 5.5 | 5.3 | 11.4 | 10.0 | 0 / 0 | not prepared / not prepared | - / - |
| `idx_source_freq_time` | 2.3 | 1.9 | 6.6 | 5.4 | 54 / 54 | Index Scan on `idx_flux_source_freq_time` / Index Scan on `idx_flux_source_freq_time` | 2,920 / 2,920 |
| `idx_source_module_freq_time` | 1.2 | 1.1 | 6.9 | 6.8 | 54 / 54 | Index Scan on `idx_flux_source_module_freq_time` / Bitmap on `idx_flux_source_module_freq_time` | 365 / 2,920 |
| `both_new_indexes` | 1.4 | 1.2 | 7.4 | 5.9 | 54 / 54 | Index Scan on `idx_flux_source_module_freq_time` / Index Scan on `idx_flux_source_freq_time` | 365 / 2,920 |
| `ext_stats_module_freq` | 5.8 | 5.3 | 12.2 | 11.1 | 0 / 54 | Bitmap on `idx_flux_source_id` / Bitmap on `idx_flux_source_id` | 9,490 / 9,490 |
| `analyze_only` | 5.8 | 5.3 | 11.5 | 10.2 | 0 / 54 | Bitmap on `idx_flux_source_id` / Bitmap on `idx_flux_source_id` | 9,490 / 9,490 |

### Sizes

| Scenario | table MB | `flux_measurements_pkey` | `idx_flux_source_freq_time` | `idx_flux_source_id` | `idx_flux_source_module_freq_time` | `idx_flux_time` | all indexes MB |
|---|---:|---:|---:|---:|---:|---:|---:|
| `baseline` | 2489 | 741 |  | 129 |  | 121 | 990 |
| `force_custom_plan` | 2489 | 741 |  | 129 |  | 121 | 990 |
| `no_prepare` | 2489 | 741 |  | 129 |  | 121 | 990 |
| `idx_source_freq_time` | 2489 | 741 | 327 | 129 |  | 121 | 1317 |
| `idx_source_module_freq_time` | 2489 | 741 |  | 129 | 922 | 121 | 1912 |
| `both_new_indexes` | 2489 | 741 | 327 | 129 | 922 | 121 | 2239 |
| `ext_stats_module_freq` | 2489 | 741 |  | 129 |  | 121 | 990 |
| `analyze_only` | 2489 | 741 |  | 129 |  | 121 | 990 |

### Daily writes

20 days, mode `json`. Same rows into every copy each day.

| Scenario | median ms/day | vs `baseline` | min | max | all indexes after, MB |
|---|---:|---:|---:|---:|---:|
| `baseline` | 2814 | +0% | 2314 | 4416 | 1052 |
| `idx_source_freq_time` | 4316 | +53% | 3763 | 5472 | 1475 |
| `idx_source_module_freq_time` | 6496 | +131% | 5546 | 10678 | 2397 |
| `both_new_indexes` | 8136 | +189% | 7220 | 11584 | 2820 |
| `ext_stats_module_freq` | 3109 | +10% | 2584 | 3751 | 1052 |
| `analyze_only` | 2904 | +3% | 2440 | 3576 | 1052 |

_Data fingerprint `e8f7f8a9`, git `3086eef`, host `local`._

# Run 2

## n_object = 100

PostgreSQL 18.7 on aarch64-unknown-linux-musl. 16 calls per function per connection, 9 connections (sources x repeats) per scenario; median ms per call. Table: 122 MB. **Bold**: more than 2x slower after the switch.

### Reads

| Scenario | instrument 1-10 | instrument 11+ | frequency 1-10 | frequency 11+ | generic plans | plan of call 11+ (instrument / frequency) | rows read (instr / freq) |
|---|---:|---:|---:|---:|---|---|---|
| `baseline` | 4.6 | **40.2** | 11.0 | **71.1** | 54 / 54 | Parallel Index Scan Backward on `idx_flux_time` / Index Scan Backward on `idx_flux_time` | 949,001 / 949,000 |
| `idx_source_freq_time` | 2.6 | 1.9 | 7.4 | 5.7 | 54 / 54 | Index Scan on `idx_flux_source_freq_time` / Index Scan on `idx_flux_source_freq_time` | 2,920 / 2,920 |
| `replace_source_id_idx` | 2.5 | 2.0 | 6.8 | 5.8 | 54 / 54 | Index Scan on `idx_flux_source_freq_time` / Index Scan on `idx_flux_source_freq_time` | 2,920 / 2,920 |
| `idx_source_freq_time_at_load` | 2.2 | 1.9 | 6.8 | 5.3 | 54 / 54 | Index Scan on `idx_flux_source_freq_time` / Index Scan on `idx_flux_source_freq_time` | 2,920 / 2,920 |

### Sizes

| Scenario | table MB | `flux_measurements_pkey` | `idx_flux_source_freq_time` | `idx_flux_source_id` | `idx_flux_time` | all indexes MB |
|---|---:|---:|---:|---:|---:|---:|
| `baseline` | 122 | 37 |  | 6 | 9 | 52 |
| `idx_source_freq_time` | 122 | 37 | 16 | 6 | 9 | 68 |
| `replace_source_id_idx` | 122 | 37 | 16 |  | 9 | 61 |
| `idx_source_freq_time_at_load` | 122 | 37 | 27 | 6 | 9 | 78 |

### Daily writes

20 days, mode `json`. Same rows into every copy each day.

| Scenario | median ms/day | vs `baseline` | min | max | all indexes after, MB |
|---|---:|---:|---:|---:|---:|
| `baseline` | 57 | +0% | 50 | 74 | 53 |
| `idx_source_freq_time` | 62 | +7% | 55 | 97 | 74 |
| `replace_source_id_idx` | 58 | +1% | 52 | 71 | 68 |
| `idx_source_freq_time_at_load` | 60 | +4% | 54 | 335 | 82 |

## n_object = 2048

PostgreSQL 18.7 on aarch64-unknown-linux-musl. 16 calls per function per connection, 9 connections (sources x repeats) per scenario; median ms per call. Table: 2,489 MB. **Bold**: more than 2x slower after the switch.

### Reads

| Scenario | instrument 1-10 | instrument 11+ | frequency 1-10 | frequency 11+ | generic plans | plan of call 11+ (instrument / frequency) | rows read (instr / freq) |
|---|---:|---:|---:|---:|---|---|---|
| `baseline` | 5.2 | 5.0 | 11.5 | 10.1 | 0 / 54 | Bitmap on `idx_flux_source_id` / Bitmap on `idx_flux_source_id` | 9,490 / 9,490 |
| `idx_source_freq_time` | 2.6 | 2.1 | 7.9 | 5.9 | 54 / 54 | Index Scan on `idx_flux_source_freq_time` / Index Scan on `idx_flux_source_freq_time` | 2,920 / 2,920 |
| `replace_source_id_idx` | 2.7 | 2.0 | 8.0 | 5.7 | 54 / 54 | Index Scan on `idx_flux_source_freq_time` / Index Scan on `idx_flux_source_freq_time` | 2,920 / 2,920 |
| `idx_source_freq_time_at_load` | 2.6 | 2.0 | 6.4 | 5.6 | 54 / 54 | Index Scan on `idx_flux_source_freq_time` / Index Scan on `idx_flux_source_freq_time` | 2,920 / 2,920 |

### Sizes

| Scenario | table MB | `flux_measurements_pkey` | `idx_flux_source_freq_time` | `idx_flux_source_id` | `idx_flux_time` | all indexes MB |
|---|---:|---:|---:|---:|---:|---:|
| `baseline` | 2489 | 741 |  | 129 | 121 | 990 |
| `idx_source_freq_time` | 2489 | 741 | 327 | 129 | 121 | 1317 |
| `replace_source_id_idx` | 2489 | 741 | 327 |  | 121 | 1189 |
| `idx_source_freq_time_at_load` | 2489 | 754 | 538 | 129 | 121 | 1542 |

### Daily writes

20 days, mode `json`. Same rows into every copy each day.

| Scenario | median ms/day | vs `baseline` | min | max | all indexes after, MB |
|---|---:|---:|---:|---:|---:|
| `baseline` | 3153 | +0% | 2573 | 3639 | 1051 |
| `idx_source_freq_time` | 4036 | +28% | 3489 | 4528 | 1475 |
| `replace_source_id_idx` | 3745 | +19% | 3493 | 4520 | 1347 |
| `idx_source_freq_time_at_load` | 3180 | +1% | 2914 | 4083 | 1646 |

_Data fingerprint `e8f7f8a9`, git `3086eef`, host `local`._
