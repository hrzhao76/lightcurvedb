## n_object = 100

### Cold cache

Caches emptied before every timed call; OS page cache: drop_caches command. Median of the samples. Pages: read from outside shared buffers.

| Scenario | Function | call 1: ms | pages | read ms | call 11: ms | pages | read ms | call 11 plan |
|---|---|---:|---:|---:|---:|---:|---:|---|
| `baseline` | instrument | 28.5 | 4,066 | 12.6 | 70.0 | 16,738 | 60.7 | 5/5 generic |
| `baseline` | frequency | 28.6 | 4,065 | 11.3 | 102.7 | 16,655 | 48.2 | 5/5 generic |
| `force_custom_plan` | instrument | 25.3 | 4,066 | 10.9 | 18.4 | 3,944 | 7.9 | 0/5 generic |
| `force_custom_plan` | frequency | 28.3 | 4,065 | 10.6 | 23.9 | 3,944 | 8.0 | 0/5 generic |
| `no_prepare` | instrument | 34.6 | 4,066 | 19.9 | 19.9 | 3,944 | 8.3 | 0/5 generic |
| `no_prepare` | frequency | 26.3 | 4,065 | 9.4 | 21.8 | 3,944 | 7.8 | 0/5 generic |
| `idx_source_freq_time` | instrument | 14.8 | 2,406 | 7.6 | 17.0 | 2,701 | 14.1 | 5/5 generic |
| `idx_source_freq_time` | frequency | 17.5 | 2,405 | 6.8 | 20.8 | 2,701 | 14.0 | 5/5 generic |
| `replace_source_id_idx` | instrument | 15.9 | 2,405 | 6.8 | 16.5 | 2,701 | 13.6 | 5/5 generic |
| `replace_source_id_idx` | frequency | 18.1 | 2,404 | 7.1 | 21.9 | 2,701 | 14.4 | 5/5 generic |
| `idx_source_freq_time_at_load` | instrument | 15.7 | 2,409 | 7.1 | 17.0 | 2,704 | 13.8 | 5/5 generic |
| `idx_source_freq_time_at_load` | frequency | 17.9 | 2,408 | 6.6 | 20.2 | 2,704 | 13.6 | 5/5 generic |

## n_object = 2048

### Cold cache

Caches emptied before every timed call; OS page cache: drop_caches command. Median of the samples. Pages: read from outside shared buffers.

| Scenario | Function | call 1: ms | pages | read ms | call 11: ms | pages | read ms | call 11 plan |
|---|---|---:|---:|---:|---:|---:|---:|---|
| `baseline` | instrument | 35.0 | 9,212 | 19.8 | 29.1 | 9,090 | 15.5 | 0/5 generic |
| `baseline` | frequency | 38.9 | 9,211 | 19.4 | 31.5 | 9,090 | 13.7 | 5/5 generic |
| `force_custom_plan` | instrument | 39.1 | 9,212 | 22.8 | 32.7 | 9,090 | 19.5 | 0/5 generic |
| `force_custom_plan` | frequency | 38.4 | 9,211 | 18.3 | 30.9 | 9,090 | 13.6 | 0/5 generic |
| `no_prepare` | instrument | 34.2 | 9,212 | 17.9 | 27.9 | 9,090 | 14.2 | 0/5 generic |
| `no_prepare` | frequency | 37.6 | 9,211 | 18.1 | 30.8 | 9,090 | 14.5 | 0/5 generic |
| `idx_source_freq_time` | instrument | 19.1 | 3,025 | 10.9 | 22.9 | 2,919 | 19.8 | 5/5 generic |
| `idx_source_freq_time` | frequency | 26.0 | 3,024 | 14.6 | 26.7 | 2,919 | 19.3 | 5/5 generic |
| `replace_source_id_idx` | instrument | 24.2 | 3,024 | 13.3 | 22.3 | 2,919 | 19.1 | 5/5 generic |
| `replace_source_id_idx` | frequency | 20.7 | 3,023 | 9.2 | 26.5 | 2,919 | 19.2 | 5/5 generic |
| `idx_source_freq_time_at_load` | instrument | 22.6 | 3,024 | 13.0 | 21.7 | 2,921 | 18.7 | 5/5 generic |
| `idx_source_freq_time_at_load` | frequency | 21.7 | 3,023 | 9.4 | 26.0 | 2,921 | 18.8 | 5/5 generic |

_Data fingerprint `e8f7f8a9`, git `3086eef`, host `local`._
