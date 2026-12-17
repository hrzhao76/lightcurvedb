## n_object = 100

PostgreSQL 18.7 on x86_64-pc-linux-musl. 16 calls per function per connection, 9 connections (sources x repeats) per scenario; median ms per call. Table: 122 MB. **Bold**: more than 2x slower after the switch.

### Reads

| Scenario | instrument 1-10 | instrument 11+ | frequency 1-10 | frequency 11+ | generic plans | plan of call 11+ (instrument / frequency) | rows read (instr / freq) |
|---|---:|---:|---:|---:|---|---|---|
| `baseline` | 12.3 | **145.6** | 26.8 | **203.3** | 54 / 54 | Parallel Index Scan Backward on `idx_flux_time` / Index Scan Backward on `idx_flux_time` | 949,001 / 949,000 |
| `force_custom_plan` | 11.9 | 11.4 | 28.6 | 25.3 | 0 / 0 | Bitmap on `idx_flux_source_id` / Bitmap on `idx_flux_source_id` | 9,490 / 9,490 |
| `replace_source_id_idx` | 6.6 | 4.4 | 21.1 | 15.9 | 54 / 54 | Index Scan on `idx_flux_source_freq_time` / Index Scan on `idx_flux_source_freq_time` | 2,920 / 2,920 |
| `replace_idx_custom_plan` | 8.0 | 6.8 | 28.7 | 28.6 | 0 / 0 | Bitmap on `idx_flux_source_freq_time` / Bitmap on `idx_flux_source_freq_time` | 2,920 / 2,920 |

### Sizes

| Scenario | table MB | `flux_measurements_pkey` | `idx_flux_source_freq_time` | `idx_flux_source_id` | `idx_flux_time` | all indexes MB |
|---|---:|---:|---:|---:|---:|---:|
| `baseline` | 122 | 36 |  | 6 | 9 | 51 |
| `force_custom_plan` | 122 | 36 |  | 6 | 9 | 51 |
| `replace_source_id_idx` | 122 | 36 | 16 |  | 9 | 61 |
| `replace_idx_custom_plan` | 122 | 36 | 16 |  | 9 | 61 |

### Cold cache

Caches emptied before every timed call; OS page cache: posix_fadvise. Median of the samples. Pages: read from outside shared buffers.

| Scenario | Function | call 1: ms | pages | read ms | call 11: ms | pages | read ms | call 11 plan |
|---|---|---:|---:|---:|---:|---:|---:|---|
| `baseline` | instrument | 406.7 | 4,067 | 365.4 | 302.4 | 16,741 | 342.1 | 15/15 generic |
| `baseline` | frequency | 430.9 | 4,066 | 352.5 | 552.3 | 16,655 | 374.5 | 15/15 generic |
| `force_custom_plan` | instrument | 412.6 | 4,067 | 359.8 | 391.1 | 3,948 | 357.8 | 0/15 generic |
| `force_custom_plan` | frequency | 431.3 | 4,066 | 359.9 | 380.0 | 3,948 | 325.6 | 0/15 generic |
| `replace_source_id_idx` | instrument | 240.5 | 2,400 | 213.2 | 430.1 | 2,701 | 419.0 | 15/15 generic |
| `replace_source_id_idx` | frequency | 246.2 | 2,399 | 207.1 | 455.7 | 2,701 | 429.9 | 15/15 generic |
| `replace_idx_custom_plan` | instrument | 234.8 | 2,400 | 209.4 | 203.0 | 2,279 | 186.4 | 0/15 generic |
| `replace_idx_custom_plan` | frequency | 253.8 | 2,399 | 203.8 | 227.1 | 2,279 | 195.7 | 0/15 generic |

## n_object = 2048

PostgreSQL 18.7 on x86_64-pc-linux-musl. 16 calls per function per connection, 9 connections (sources x repeats) per scenario; median ms per call. Table: 2,489 MB. **Bold**: more than 2x slower after the switch.

### Reads

| Scenario | instrument 1-10 | instrument 11+ | frequency 1-10 | frequency 11+ | generic plans | plan of call 11+ (instrument / frequency) | rows read (instr / freq) |
|---|---:|---:|---:|---:|---|---|---|
| `baseline` | 14.3 | 13.6 | 32.1 | 33.6 | 0 / 54 | Bitmap on `idx_flux_source_id` / Bitmap on `idx_flux_source_id` | 9,490 / 9,490 |
| `force_custom_plan` | 14.5 | 13.7 | 28.4 | 29.3 | 0 / 0 | Bitmap on `idx_flux_source_id` / Bitmap on `idx_flux_source_id` | 9,490 / 9,490 |
| `replace_source_id_idx` | 6.0 | 3.7 | 19.5 | 14.7 | 54 / 54 | Index Scan on `idx_flux_source_freq_time` / Index Scan on `idx_flux_source_freq_time` | 2,920 / 2,920 |
| `replace_idx_custom_plan` | 6.2 | 6.1 | 19.4 | 20.3 | 0 / 0 | Bitmap on `idx_flux_source_freq_time` / Bitmap on `idx_flux_source_freq_time` | 2,920 / 2,920 |

### Sizes

| Scenario | table MB | `flux_measurements_pkey` | `idx_flux_source_freq_time` | `idx_flux_source_id` | `idx_flux_time` | all indexes MB |
|---|---:|---:|---:|---:|---:|---:|
| `baseline` | 2489 | 753 |  | 129 | 121 | 1002 |
| `force_custom_plan` | 2489 | 753 |  | 129 | 121 | 1002 |
| `replace_source_id_idx` | 2489 | 753 | 327 |  | 121 | 1201 |
| `replace_idx_custom_plan` | 2489 | 753 | 327 |  | 121 | 1201 |

### Cold cache

Caches emptied before every timed call; OS page cache: posix_fadvise. Median of the samples. Pages: read from outside shared buffers.

| Scenario | Function | call 1: ms | pages | read ms | call 11: ms | pages | read ms | call 11 plan |
|---|---|---:|---:|---:|---:|---:|---:|---|
| `baseline` | instrument | 931.9 | 9,236 | 870.9 | 759.2 | 9,112 | 707.4 | 0/15 generic |
| `baseline` | frequency | 799.9 | 9,235 | 722.1 | 807.5 | 9,112 | 738.0 | 15/15 generic |
| `force_custom_plan` | instrument | 815.7 | 9,236 | 748.1 | 774.9 | 9,112 | 722.5 | 0/15 generic |
| `force_custom_plan` | frequency | 807.7 | 9,235 | 724.3 | 807.3 | 9,112 | 734.0 | 0/15 generic |
| `replace_source_id_idx` | instrument | 296.2 | 3,025 | 260.5 | 662.6 | 2,920 | 646.5 | 15/15 generic |
| `replace_source_id_idx` | frequency | 292.9 | 3,024 | 245.8 | 661.3 | 2,920 | 630.8 | 15/15 generic |
| `replace_idx_custom_plan` | instrument | 281.8 | 3,025 | 255.0 | 265.2 | 2,899 | 246.2 | 0/15 generic |
| `replace_idx_custom_plan` | frequency | 285.9 | 3,024 | 242.7 | 256.0 | 2,899 | 220.5 | 0/15 generic |

_Data fingerprint `e8f7f8a9`, git `0c3617b`, host `rn-dev04`._
