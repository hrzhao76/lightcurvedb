## n_object = 100

PostgreSQL 18.7 on aarch64-unknown-linux-musl. 16 calls per function per connection, 9 connections (sources x repeats) per scenario; median ms per call. Table: 122 MB. **Bold**: more than 2x slower after the switch.

### Reads

| Scenario | instrument 1-10 | instrument 11+ | frequency 1-10 | frequency 11+ | generic plans | plan of call 11+ (instrument / frequency) | rows read (instr / freq) |
|---|---:|---:|---:|---:|---|---|---|
| `baseline` | 4.7 | **41.6** | 10.8 | **73.9** | 54 / 54 | Parallel Index Scan Backward on `idx_flux_time` / Index Scan Backward on `idx_flux_time` | 949,001 / 949,000 |
| `force_custom_plan` | 4.4 | 4.5 | 9.5 | 8.5 | 0 / 0 | Bitmap on `idx_flux_source_id` / Bitmap on `idx_flux_source_id` | 9,490 / 9,490 |
| `replace_source_id_idx` | 2.5 | 1.9 | 6.7 | 5.5 | 54 / 54 | Index Scan on `idx_flux_source_freq_time` / Index Scan on `idx_flux_source_freq_time` | 2,920 / 2,920 |
| `replace_idx_custom_plan` | 2.3 | 2.5 | 6.7 | 6.3 | 0 / 0 | Bitmap on `idx_flux_source_freq_time` / Bitmap on `idx_flux_source_freq_time` | 2,920 / 2,920 |

### Sizes

| Scenario | table MB | `flux_measurements_pkey` | `idx_flux_source_freq_time` | `idx_flux_source_id` | `idx_flux_time` | all indexes MB |
|---|---:|---:|---:|---:|---:|---:|
| `baseline` | 122 | 37 |  | 6 | 9 | 52 |
| `force_custom_plan` | 122 | 37 |  | 6 | 9 | 52 |
| `replace_source_id_idx` | 122 | 37 | 16 |  | 9 | 61 |
| `replace_idx_custom_plan` | 122 | 37 | 16 |  | 9 | 61 |

### Cold cache

Caches emptied before every timed call; OS page cache: drop_caches command. Median of the samples. Pages: read from outside shared buffers.

| Scenario | Function | call 1: ms | pages | read ms | call 11: ms | pages | read ms | call 11 plan |
|---|---|---:|---:|---:|---:|---:|---:|---|
| `baseline` | instrument | 23.0 | 4,070 | 10.2 | 69.3 | 16,738 | 63.4 | 15/15 generic |
| `baseline` | frequency | 26.3 | 4,069 | 10.7 | 114.4 | 16,655 | 54.4 | 15/15 generic |
| `force_custom_plan` | instrument | 23.9 | 4,070 | 11.5 | 19.3 | 3,948 | 9.6 | 0/15 generic |
| `force_custom_plan` | frequency | 26.8 | 4,069 | 10.6 | 23.8 | 3,948 | 8.9 | 0/15 generic |
| `replace_source_id_idx` | instrument | 12.9 | 2,403 | 6.2 | 16.7 | 2,701 | 13.9 | 15/15 generic |
| `replace_source_id_idx` | frequency | 17.3 | 2,402 | 6.2 | 21.2 | 2,701 | 13.9 | 15/15 generic |
| `replace_idx_custom_plan` | instrument | 13.1 | 2,403 | 6.2 | 10.2 | 2,279 | 5.0 | 0/15 generic |
| `replace_idx_custom_plan` | frequency | 17.0 | 2,402 | 6.0 | 15.8 | 2,279 | 5.8 | 0/15 generic |

## n_object = 2048

PostgreSQL 18.7 on aarch64-unknown-linux-musl. 16 calls per function per connection, 9 connections (sources x repeats) per scenario; median ms per call. Table: 2,489 MB. **Bold**: more than 2x slower after the switch.

### Reads

| Scenario | instrument 1-10 | instrument 11+ | frequency 1-10 | frequency 11+ | generic plans | plan of call 11+ (instrument / frequency) | rows read (instr / freq) |
|---|---:|---:|---:|---:|---|---|---|
| `baseline` | 5.3 | 5.0 | 11.4 | 10.1 | 0 / 54 | Bitmap on `idx_flux_source_id` / Bitmap on `idx_flux_source_id` | 9,490 / 9,490 |
| `force_custom_plan` | 5.2 | 5.0 | 11.5 | 9.7 | 0 / 0 | Bitmap on `idx_flux_source_id` / Bitmap on `idx_flux_source_id` | 9,490 / 9,490 |
| `replace_source_id_idx` | 2.2 | 1.6 | 6.3 | 5.3 | 54 / 54 | Index Scan on `idx_flux_source_freq_time` / Index Scan on `idx_flux_source_freq_time` | 2,920 / 2,920 |
| `replace_idx_custom_plan` | 2.2 | 2.4 | 6.7 | 6.3 | 0 / 0 | Bitmap on `idx_flux_source_freq_time` / Bitmap on `idx_flux_source_freq_time` | 2,920 / 2,920 |

### Sizes

| Scenario | table MB | `flux_measurements_pkey` | `idx_flux_source_freq_time` | `idx_flux_source_id` | `idx_flux_time` | all indexes MB |
|---|---:|---:|---:|---:|---:|---:|
| `baseline` | 2489 | 741 |  | 129 | 121 | 990 |
| `force_custom_plan` | 2489 | 741 |  | 129 | 121 | 990 |
| `replace_source_id_idx` | 2489 | 741 | 327 |  | 121 | 1189 |
| `replace_idx_custom_plan` | 2489 | 741 | 327 |  | 121 | 1189 |

### Cold cache

Caches emptied before every timed call; OS page cache: drop_caches command. Median of the samples. Pages: read from outside shared buffers.

| Scenario | Function | call 1: ms | pages | read ms | call 11: ms | pages | read ms | call 11 plan |
|---|---|---:|---:|---:|---:|---:|---:|---|
| `baseline` | instrument | 36.9 | 9,234 | 20.4 | 28.7 | 9,112 | 15.2 | 0/15 generic |
| `baseline` | frequency | 39.9 | 9,233 | 18.4 | 35.2 | 9,112 | 16.7 | 15/15 generic |
| `force_custom_plan` | instrument | 36.0 | 9,234 | 19.3 | 32.0 | 9,112 | 17.0 | 0/15 generic |
| `force_custom_plan` | frequency | 39.5 | 9,233 | 19.8 | 34.7 | 9,112 | 17.5 | 0/15 generic |
| `replace_source_id_idx` | instrument | 17.2 | 3,023 | 9.3 | 23.0 | 2,920 | 19.5 | 15/15 generic |
| `replace_source_id_idx` | frequency | 22.1 | 3,022 | 9.7 | 27.5 | 2,920 | 20.0 | 15/15 generic |
| `replace_idx_custom_plan` | instrument | 17.6 | 3,023 | 9.7 | 14.4 | 2,899 | 8.4 | 0/15 generic |
| `replace_idx_custom_plan` | frequency | 21.3 | 3,022 | 9.3 | 19.8 | 2,899 | 9.1 | 0/15 generic |

_Data fingerprint `e8f7f8a9`, git `905437c`, host `local`._
