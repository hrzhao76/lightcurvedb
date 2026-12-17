# Run-to-run spread: run1, run2, run3, run4

## n_object = 100

### Reads, calls 11+ (ms)

| Scenario | Function | run1 | run2 | run3 | run4 | Spread |
|---|---|---:|---:|---:|---:|---:|
| baseline | instrument | 41.6 | 40.2 | 42.7 | 41.3 | 6% |
| baseline | frequency | 72.8 | 71.1 | 73.5 | 72.2 | 3% |
| analyze_only | instrument | 41.3 | – | – | – |  |
| analyze_only | frequency | 74.4 | – | – | – |  |
| both_new_indexes | instrument | 1.1 | – | – | – |  |
| both_new_indexes | frequency | 5.4 | – | – | – |  |
| ext_stats_module_freq | instrument | 41.5 | – | – | – |  |
| ext_stats_module_freq | frequency | 72.9 | – | – | – |  |
| force_custom_plan | instrument | 4.7 | – | 4.3 | 4.5 | 10% |
| force_custom_plan | frequency | 9.1 | – | 8.4 | 10.5 | 26% |
| idx_source_freq_time | instrument | 1.7 | 1.9 | 1.6 | 1.7 | 19% |
| idx_source_freq_time | frequency | 5.5 | 5.7 | 5.3 | 5.6 | 8% |
| idx_source_module_freq_time | instrument | 1.5 | – | – | – |  |
| idx_source_module_freq_time | frequency | 81.9 | – | – | – |  |
| no_prepare | instrument | 4.6 | – | 4.4 | 4.6 | 4% |
| no_prepare | frequency | 9.4 | – | 8.5 | 8.7 | 10% |
| idx_source_freq_time_at_load | instrument | – | 1.9 | 1.7 | 1.6 | 20% |
| idx_source_freq_time_at_load | frequency | – | 5.3 | 5.9 | 5.2 | 14% |
| replace_source_id_idx | instrument | – | 2.0 | 1.5 | 1.6 | 30% |
| replace_source_id_idx | frequency | – | 5.8 | 5.7 | 5.6 | 3% |

### Reads relative to baseline of the same run

| Scenario | Function | run1 | run2 | run3 | run4 | Spread |
|---|---|---:|---:|---:|---:|---:|
| analyze_only | instrument | 0.99x | – | – | – |  |
| analyze_only | frequency | 1.02x | – | – | – |  |
| both_new_indexes | instrument | 0.03x | – | – | – |  |
| both_new_indexes | frequency | 0.07x | – | – | – |  |
| ext_stats_module_freq | instrument | 1.00x | – | – | – |  |
| ext_stats_module_freq | frequency | 1.00x | – | – | – |  |
| force_custom_plan | instrument | 0.11x | – | 0.10x | 0.11x | 12% |
| force_custom_plan | frequency | 0.13x | – | 0.11x | 0.15x | 28% |
| idx_source_freq_time | instrument | 0.04x | 0.05x | 0.04x | 0.04x | 26% |
| idx_source_freq_time | frequency | 0.08x | 0.08x | 0.07x | 0.08x | 11% |
| idx_source_module_freq_time | instrument | 0.04x | – | – | – |  |
| idx_source_module_freq_time | frequency | 1.13x | – | – | – |  |
| no_prepare | instrument | 0.11x | – | 0.10x | 0.11x | 7% |
| no_prepare | frequency | 0.13x | – | 0.12x | 0.12x | 11% |
| idx_source_freq_time_at_load | instrument | – | 0.05x | 0.04x | 0.04x | 23% |
| idx_source_freq_time_at_load | frequency | – | 0.07x | 0.08x | 0.07x | 12% |
| replace_source_id_idx | instrument | – | 0.05x | 0.04x | 0.04x | 38% |
| replace_source_id_idx | frequency | – | 0.08x | 0.08x | 0.08x | 5% |

### Daily writes

| Scenario | run1 | run2 | run3 | run4 |
|---|---:|---:|---:|---:|
| baseline | 71 ms | 57 ms | 58 ms | 58 ms |
| idx_source_freq_time | +9% | +7% | +9% | +10% |
| idx_source_module_freq_time | +23% | – | – | – |
| both_new_indexes | +35% | – | – | – |
| ext_stats_module_freq | -2% | – | – | – |
| analyze_only | -2% | – | – | – |
| replace_source_id_idx | – | +1% | +4% | +6% |
| idx_source_freq_time_at_load | – | +4% | +4% | +8% |

## n_object = 2048

### Reads, calls 11+ (ms)

| Scenario | Function | run1 | run2 | run3 | run4 | Spread |
|---|---|---:|---:|---:|---:|---:|
| baseline | instrument | 6.3 | 5.0 | 5.8 | 5.0 | 25% |
| baseline | frequency | 10.3 | 10.1 | 11.3 | 10.0 | 13% |
| analyze_only | instrument | 5.3 | – | – | – |  |
| analyze_only | frequency | 10.2 | – | – | – |  |
| both_new_indexes | instrument | 1.2 | – | – | – |  |
| both_new_indexes | frequency | 5.9 | – | – | – |  |
| ext_stats_module_freq | instrument | 5.3 | – | – | – |  |
| ext_stats_module_freq | frequency | 11.1 | – | – | – |  |
| force_custom_plan | instrument | 5.5 | – | 5.5 | 5.0 | 10% |
| force_custom_plan | frequency | 9.6 | – | 9.9 | 9.4 | 6% |
| idx_source_freq_time | instrument | 1.9 | 2.1 | 1.6 | 1.6 | 34% |
| idx_source_freq_time | frequency | 5.4 | 5.9 | 5.5 | 5.3 | 12% |
| idx_source_module_freq_time | instrument | 1.1 | – | – | – |  |
| idx_source_module_freq_time | frequency | 6.8 | – | – | – |  |
| no_prepare | instrument | 5.3 | – | 5.3 | 5.1 | 4% |
| no_prepare | frequency | 10.0 | – | 10.4 | 9.7 | 7% |
| idx_source_freq_time_at_load | instrument | – | 2.0 | 1.5 | 1.8 | 28% |
| idx_source_freq_time_at_load | frequency | – | 5.6 | 5.2 | 5.4 | 8% |
| replace_source_id_idx | instrument | – | 2.0 | 1.7 | 2.0 | 19% |
| replace_source_id_idx | frequency | – | 5.7 | 5.4 | 5.7 | 6% |

### Reads relative to baseline of the same run

| Scenario | Function | run1 | run2 | run3 | run4 | Spread |
|---|---|---:|---:|---:|---:|---:|
| analyze_only | instrument | 0.83x | – | – | – |  |
| analyze_only | frequency | 0.99x | – | – | – |  |
| both_new_indexes | instrument | 0.19x | – | – | – |  |
| both_new_indexes | frequency | 0.58x | – | – | – |  |
| ext_stats_module_freq | instrument | 0.83x | – | – | – |  |
| ext_stats_module_freq | frequency | 1.07x | – | – | – |  |
| force_custom_plan | instrument | 0.87x | – | 0.94x | 0.99x | 15% |
| force_custom_plan | frequency | 0.93x | – | 0.87x | 0.93x | 7% |
| idx_source_freq_time | instrument | 0.31x | 0.42x | 0.27x | 0.31x | 53% |
| idx_source_freq_time | frequency | 0.52x | 0.59x | 0.48x | 0.53x | 22% |
| idx_source_module_freq_time | instrument | 0.17x | – | – | – |  |
| idx_source_module_freq_time | frequency | 0.65x | – | – | – |  |
| no_prepare | instrument | 0.84x | – | 0.90x | 1.01x | 21% |
| no_prepare | frequency | 0.97x | – | 0.92x | 0.96x | 6% |
| idx_source_freq_time_at_load | instrument | – | 0.39x | 0.26x | 0.36x | 49% |
| idx_source_freq_time_at_load | frequency | – | 0.55x | 0.46x | 0.53x | 22% |
| replace_source_id_idx | instrument | – | 0.40x | 0.29x | 0.39x | 38% |
| replace_source_id_idx | frequency | – | 0.57x | 0.48x | 0.57x | 19% |

### Daily writes

| Scenario | run1 | run2 | run3 | run4 |
|---|---:|---:|---:|---:|
| baseline | 2,814 ms | 3,153 ms | 3,120 ms | 3,077 ms |
| idx_source_freq_time | +53% | +28% | +28% | +28% |
| idx_source_module_freq_time | +131% | – | – | – |
| both_new_indexes | +189% | – | – | – |
| ext_stats_module_freq | +10% | – | – | – |
| analyze_only | +3% | – | – | – |
| replace_source_id_idx | – | +19% | +26% | +23% |
| idx_source_freq_time_at_load | – | +1% | +0% | +6% |
