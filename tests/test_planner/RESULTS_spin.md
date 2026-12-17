# Planner scenarios on NERSC Spin

First runs on Spin, 2026-12-17. Compare with the laptop: [`RESULTS_local.md`](RESULTS_local.md).

| | |
|---|---|
| Runs | `lcb-planner-4cjnv`: smoke test, n = 100, `baseline` and `force_custom_plan`, load + test + cold. `lcb-planner-7qdvk`: main run, n = 100 and 2048, 6 scenarios, load + test + write + cold |
| Node | `rn-dev04` (both runs), x86_64. Pod limits: Postgres 2 CPU / 4 GiB, bench 1 CPU / 2 GiB |
| PostgreSQL | 18.7 (`postgres:18-alpine`), default settings (`shared_buffers` 128 MB, `effective_io_concurrency` 16, `io_method` worker) |
| Code | git `a1e906d` (the image is tagged `6337acf`, but was built from `a1e906d`) |
| Raw results | `results/spin/<run>/`; generated tables: `results/spin/lcb-planner-7qdvk/summary.md` |

## Summary

| | n = 100 instrument | n = 100 frequency | n = 2048 instrument | n = 2048 frequency |
|---|---:|---:|---:|---:|
| Warm, calls 11+, `baseline` | **160.5 ms** | **225.3 ms** | 13.6 ms | 26.0 ms |
| Warm, calls 11+, `force_custom_plan` | 11.9 | 29.4 | 13.3 | 30.0 |
| Warm, calls 11+, new index (3 variants) | 3.8-4.2 | 15.5-18.4 | 3.8-3.9 | 15.1-17.5 |
| Cold, call 1, without new index | 0.4-1.4 s | | 1.5-3.8 s | |
| Cold, call 1, new index | 0.26-0.63 s | | 0.32-0.62 s | |
| Cold, call 11, new index (generic plan) | 0.44-1.13 s | | 0.87-1.01 s | |

Cold rows: medians per scenario and function, range over the scenarios. Writes: see below; on Spin they were too noisy to compare.

## Findings

**1. The slowdown and both fixes reproduce on Spin.** At n = 100, from the 11th call `baseline` is 12.5x slower for instrument (12.8 → 160.5 ms) and 7.2x for frequency (31.1 → 225.3 ms), with the same generic plan as on the laptop: a backward scan of `idx_flux_time` over all 949,000 rows. `force_custom_plan` and `no_prepare` remove it. The smoke run agrees with the main run within 1-8%.

**2. The new index gives the same speedup as on the laptop.** At n = 2048, `(source_id, frequency, time)` makes warm reads 3.5x faster for instrument (13.6 → 3.8 ms) and 1.7x for frequency (26.0 → 15.1 ms); laptop: 2.4-3.8x and 1.7-2.2x. The three variants read the same. Sizes are identical to the laptop (327 MB built, 538 MB grown at load).

**3. Spin is 2.5-6x slower than the laptop, mostly on disk.**

| | Spin | Laptop |
|---|---:|---:|
| Warm custom plan, n = 100 instrument | 11.9 ms | 4.5 ms |
| Load, n = 2048 | 3,428 s (57 min) | 690 s |
| Load, n = 2048 with the index (`at_load`) | 4,021 s | 807 s |
| Daily write, n = 2048 `baseline` | 18.9 s (9.9-58.7) | 3.1 s (2.3-4.4) |
| Cold random page read | 90-560 µs | ~100 µs (SSD) |

**4. On a cold cache a lightcurve takes seconds, and the new index cuts it 3-5x.** Without the new index a lightcurve reads every page holding any row of the source: 9,212 pages at n = 2048, 1.5-3.8 s. With it, it reads 3,025 pages, 0.32-0.62 s. The page counts match the laptop exactly. The times are 0.1-0.4 ms per page, so they are dominated by waiting for the disk.

**5. On a cold cache the generic plan of the new index loses prefetching.** Calls 1-5 get a custom plan, a Bitmap Heap Scan, which PostgreSQL 18 prefetches (`effective_io_concurrency` 16). From call 11 the generic plan is a plain Index Scan, which reads one page at a time. Same pages, 2-3x slower: 0.87-1.01 s instead of 0.32-0.62 s at n = 2048, in all three index scenarios. Warm, the Index Scan is the faster one (3.8 ms vs 6-7 ms for calls 1-10). So the best plan depends on whether the data is in memory, and `new index + force_custom_plan` (not tested yet as a scenario) is the combination to try if lightcurves are often read cold.

**6. At n = 100 the "bad" generic plan is not bad on a cold cache.** It reads 16,700 pages, 4x more than the custom plan, but in table order, which the disk serves fast (about 30 µs per page). So it takes 0.4-0.8 s, about the same as the custom plan's 3,944 scattered pages. Its 12x slowdown is a warm-cache, CPU effect. At n = 2048 the planner does not pick this plan.

**7. Write costs could not be measured on Spin.** Daily writes at n = 2048 swung from 9.9 to 58.7 s for the same scenario. Even comparing scenarios day by day (they are written in rotating order each day), the ratio to `baseline` has quartiles from -34% to +141% for `idx_source_freq_time_at_load`. The medians (+10%, +23%, +4%) are within that noise. At n = 100 all three index scenarios cost +10% to +17%, with overlapping spreads. Use the laptop's write results (+28% fresh index, +19-26% replacing, 0-6% grown at load).

**8. The disk on this node drifts over minutes.** In the cold step, samples of one scenario agree (e.g. `force_custom_plan` instrument: 341-374 µs per page), but scenarios run a few minutes apart differ 2-3x on the same pages and plan (`baseline`, `force_custom_plan` and `no_prepare` read the same 9,212 pages: 223-260, 341-374 and 113-205 µs per page). The cold step runs scenarios one after the other, so drift shows up as a difference between scenarios. Only differences of 3x or more, or ones that repeat across scenarios (finding 5), are safe.

## What this changes

- **The recommendation holds.** `force_custom_plan` fixes the slowdown; replacing `idx_flux_source_id` with `(source_id, frequency, time)` makes reads 1.7-3.5x faster warm and 3-5x faster cold, for about +400 MB at 19 million rows.
- **Cold reads matter more than the planner slowdown, if the production data does not fit in memory.** A cold lightcurve costs 1.5-3.8 s here without the new index; the planner slowdown costs 0.15 s warm.
- **New question:** with the new index, should generic plans be turned off too? Warm: generic is faster (3.8 vs ~6 ms). Cold: custom is 2-3x faster (prefetch).

## Next

1. Done: scenario `replace_idx_custom_plan` (`replace_source_id_idx` + `plan_cache_mode = force_custom_plan`). It shares the database of `replace_source_id_idx`, so it costs no load or disk. On the laptop, warm, it costs 0.6 ms (instrument) and 1 ms (frequency) more than the generic plan at n = 2048.
2. Done: the cold step interleaves the scenarios, and `LCB_COLD_SAMPLES` sets the samples per run. To run on Spin: "Cold-cache follow-up" in `k8s/README.md`.
3. Ask NERSC what backs `emptyDir` on the Spin nodes, or check with `LCB_HOLD=1` (`df -h /var/lib/postgresql`, `cat /proc/mounts`). It is much slower and more variable than a local SSD, which affects writes most.
4. Writes on Spin need more days or more repeats before they say anything; the laptop numbers are better for now.
