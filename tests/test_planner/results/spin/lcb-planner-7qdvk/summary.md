## n_object = 100

PostgreSQL 18.7 on x86_64-pc-linux-musl. 16 calls per function per connection, 9 connections (sources x repeats) per scenario; median ms per call. Table: 122 MB. **Bold**: more than 2x slower after the switch.

### Reads

| Scenario | instrument 1-10 | instrument 11+ | frequency 1-10 | frequency 11+ | generic plans | plan of call 11+ (instrument / frequency) | rows read (instr / freq) |
|---|---:|---:|---:|---:|---|---|---|
| `baseline` | 12.8 | **160.5** | 31.1 | **225.3** | 54 / 54 | Parallel Index Scan Backward on `idx_flux_time` / Index Scan Backward on `idx_flux_time` | 949,001 / 949,000 |
| `force_custom_plan` | 12.7 | 11.9 | 30.1 | 29.4 | 0 / 0 | Bitmap on `idx_flux_source_id` / Bitmap on `idx_flux_source_id` | 9,490 / 9,490 |
| `no_prepare` | 12.0 | 12.3 | 27.6 | 30.8 | 0 / 0 | not prepared / not prepared | - / - |
| `idx_source_freq_time` | 6.3 | 4.0 | 23.8 | 17.4 | 54 / 54 | Index Scan on `idx_flux_source_freq_time` / Index Scan on `idx_flux_source_freq_time` | 2,920 / 2,920 |
| `replace_source_id_idx` | 6.7 | 4.2 | 21.9 | 15.5 | 54 / 54 | Index Scan on `idx_flux_source_freq_time` / Index Scan on `idx_flux_source_freq_time` | 2,920 / 2,920 |
| `idx_source_freq_time_at_load` | 6.1 | 3.8 | 22.6 | 18.4 | 54 / 54 | Index Scan on `idx_flux_source_freq_time` / Index Scan on `idx_flux_source_freq_time` | 2,920 / 2,920 |

### Sizes

| Scenario | table MB | `flux_measurements_pkey` | `idx_flux_source_freq_time` | `idx_flux_source_id` | `idx_flux_time` | all indexes MB |
|---|---:|---:|---:|---:|---:|---:|
| `baseline` | 122 | 36 |  | 6 | 9 | 51 |
| `force_custom_plan` | 122 | 36 |  | 6 | 9 | 51 |
| `no_prepare` | 122 | 36 |  | 6 | 9 | 51 |
| `idx_source_freq_time` | 122 | 36 | 16 | 6 | 9 | 67 |
| `replace_source_id_idx` | 122 | 36 | 16 |  | 9 | 61 |
| `idx_source_freq_time_at_load` | 122 | 36 | 27 | 6 | 9 | 78 |

### Daily writes

20 days, mode `json`. Same rows into every copy each day.

| Scenario | median ms/day | vs `baseline` | min | max | all indexes after, MB |
|---|---:|---:|---:|---:|---:|
| `baseline` | 176 | +0% | 160 | 399 | 53 |
| `idx_source_freq_time` | 198 | +13% | 177 | 388 | 74 |
| `replace_source_id_idx` | 202 | +15% | 173 | 440 | 67 |
| `idx_source_freq_time_at_load` | 200 | +14% | 176 | 296 | 82 |

### Cold cache

Caches emptied before every timed call; OS page cache: posix_fadvise. Median of the samples. Pages: read from outside shared buffers.

| Scenario | Function | call 1: ms | pages | read ms | call 11: ms | pages | read ms | call 11 plan |
|---|---|---:|---:|---:|---:|---:|---:|---|
| `baseline` | instrument | 702.9 | 4,065 | 650.9 | 394.3 | 16,738 | 481.0 | 5/5 generic |
| `baseline` | frequency | 1377.2 | 4,067 | 1301.8 | 839.3 | 16,655 | 647.5 | 5/5 generic |
| `force_custom_plan` | instrument | 1175.9 | 4,068 | 1120.1 | 519.2 | 3,944 | 488.5 | 0/5 generic |
| `force_custom_plan` | frequency | 1177.9 | 4,067 | 1106.7 | 1138.7 | 3,944 | 1077.0 | 0/5 generic |
| `no_prepare` | instrument | 446.7 | 4,068 | 401.4 | 863.6 | 3,944 | 829.3 | 0/5 generic |
| `no_prepare` | frequency | 477.0 | 4,067 | 419.2 | 1079.1 | 3,944 | 1029.3 | 0/5 generic |
| `idx_source_freq_time` | instrument | 634.9 | 2,408 | 601.1 | 558.5 | 2,701 | 546.7 | 5/5 generic |
| `idx_source_freq_time` | frequency | 277.7 | 2,407 | 237.9 | 446.0 | 2,701 | 422.5 | 5/5 generic |
| `replace_source_id_idx` | instrument | 258.8 | 2,407 | 230.5 | 443.8 | 2,701 | 432.8 | 5/5 generic |
| `replace_source_id_idx` | frequency | 275.4 | 2,406 | 231.8 | 486.0 | 2,701 | 457.2 | 5/5 generic |
| `idx_source_freq_time_at_load` | instrument | 299.6 | 2,405 | 271.3 | 495.4 | 2,704 | 484.9 | 5/5 generic |
| `idx_source_freq_time_at_load` | frequency | 315.0 | 2,404 | 274.5 | 1134.1 | 2,704 | 1104.4 | 5/5 generic |

## n_object = 2048

PostgreSQL 18.7 on x86_64-pc-linux-musl. 16 calls per function per connection, 9 connections (sources x repeats) per scenario; median ms per call. Table: 2,489 MB. **Bold**: more than 2x slower after the switch.

### Reads

| Scenario | instrument 1-10 | instrument 11+ | frequency 1-10 | frequency 11+ | generic plans | plan of call 11+ (instrument / frequency) | rows read (instr / freq) |
|---|---:|---:|---:|---:|---|---|---|
| `baseline` | 14.0 | 13.6 | 27.1 | 26.0 | 0 / 54 | Bitmap on `idx_flux_source_id` / Bitmap on `idx_flux_source_id` | 9,490 / 9,490 |
| `force_custom_plan` | 14.2 | 13.3 | 29.1 | 30.0 | 0 / 0 | Bitmap on `idx_flux_source_id` / Bitmap on `idx_flux_source_id` | 9,490 / 9,490 |
| `no_prepare` | 14.0 | 13.5 | 27.3 | 26.5 | 0 / 0 | not prepared / not prepared | - / - |
| `idx_source_freq_time` | 6.1 | 3.8 | 19.6 | 15.1 | 54 / 54 | Index Scan on `idx_flux_source_freq_time` / Index Scan on `idx_flux_source_freq_time` | 2,920 / 2,920 |
| `replace_source_id_idx` | 7.0 | 3.9 | 19.5 | 15.5 | 54 / 54 | Index Scan on `idx_flux_source_freq_time` / Index Scan on `idx_flux_source_freq_time` | 2,920 / 2,920 |
| `idx_source_freq_time_at_load` | 7.1 | 3.8 | 21.6 | 17.5 | 54 / 54 | Index Scan on `idx_flux_source_freq_time` / Index Scan on `idx_flux_source_freq_time` | 2,920 / 2,920 |

### Sizes

| Scenario | table MB | `flux_measurements_pkey` | `idx_flux_source_freq_time` | `idx_flux_source_id` | `idx_flux_time` | all indexes MB |
|---|---:|---:|---:|---:|---:|---:|
| `baseline` | 2489 | 749 |  | 129 | 121 | 998 |
| `force_custom_plan` | 2489 | 749 |  | 129 | 121 | 998 |
| `no_prepare` | 2489 | 749 |  | 129 | 121 | 998 |
| `idx_source_freq_time` | 2489 | 749 | 327 | 129 | 121 | 1325 |
| `replace_source_id_idx` | 2489 | 749 | 327 |  | 121 | 1197 |
| `idx_source_freq_time_at_load` | 2489 | 750 | 538 | 129 | 121 | 1537 |

### Daily writes

20 days, mode `json`. Same rows into every copy each day.

| Scenario | median ms/day | vs `baseline` | min | max | all indexes after, MB |
|---|---:|---:|---:|---:|---:|
| `baseline` | 18946 | +0% | 9882 | 58710 | 1062 |
| `idx_source_freq_time` | 20762 | +10% | 11704 | 81476 | 1485 |
| `replace_source_id_idx` | 23231 | +23% | 11085 | 70502 | 1357 |
| `idx_source_freq_time_at_load` | 19764 | +4% | 11178 | 61444 | 1643 |

### Cold cache

Caches emptied before every timed call; OS page cache: posix_fadvise. Median of the samples. Pages: read from outside shared buffers.

| Scenario | Function | call 1: ms | pages | read ms | call 11: ms | pages | read ms | call 11 plan |
|---|---|---:|---:|---:|---:|---:|---:|---|
| `baseline` | instrument | 2184.0 | 9,213 | 2096.5 | 2321.9 | 9,090 | 2266.3 | 0/5 generic |
| `baseline` | frequency | 3821.8 | 9,212 | 3733.7 | 2548.5 | 9,090 | 2479.4 | 5/5 generic |
| `force_custom_plan` | instrument | 3420.4 | 9,213 | 3349.5 | 2475.0 | 9,090 | 2419.4 | 0/5 generic |
| `force_custom_plan` | frequency | 1495.6 | 9,212 | 1422.4 | 1327.4 | 9,090 | 1270.0 | 0/5 generic |
| `no_prepare` | instrument | 1652.5 | 9,213 | 1589.2 | 1946.0 | 9,090 | 1895.8 | 0/5 generic |
| `no_prepare` | frequency | 1666.5 | 9,212 | 1588.3 | 1232.0 | 9,090 | 1170.3 | 0/5 generic |
| `idx_source_freq_time` | instrument | 603.1 | 3,026 | 572.6 | 908.7 | 2,919 | 891.3 | 5/5 generic |
| `idx_source_freq_time` | frequency | 350.0 | 3,025 | 306.6 | 1004.5 | 2,919 | 974.1 | 5/5 generic |
| `replace_source_id_idx` | instrument | 352.1 | 3,025 | 324.6 | 900.6 | 2,919 | 882.9 | 5/5 generic |
| `replace_source_id_idx` | frequency | 323.4 | 3,024 | 282.3 | 1010.5 | 2,919 | 980.4 | 5/5 generic |
| `idx_source_freq_time_at_load` | instrument | 617.7 | 3,036 | 586.6 | 869.2 | 2,921 | 852.9 | 5/5 generic |
| `idx_source_freq_time_at_load` | frequency | 436.6 | 3,035 | 388.0 | 929.5 | 2,921 | 899.7 | 5/5 generic |

_Data fingerprint `e8f7f8a9`, git `a1e906d`, host `rn-dev04`._
