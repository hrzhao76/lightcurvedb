#!/usr/bin/env bash
# Repeat runs (no load: the databases from run 1 and 2 are reused). Usage: run.sh <out dir>
set -euo pipefail
cd "$(dirname "$0")/../../.."
OUT=$1
PY=../.venv/bin/python
SC="baseline force_custom_plan no_prepare idx_source_freq_time replace_source_id_idx idx_source_freq_time_at_load"
echo "=== test $(date)";  $PY repro_slow_lightcurve.py test --n-object 100 2048 --scenario $SC --out-dir $OUT
echo "=== write n100 $(date)";  $PY bench_write_index.py --n-object 100 --scenario $SC --out-dir $OUT
echo "=== write n2048 $(date)"; $PY bench_write_index.py --n-object 2048 --scenario $SC --out-dir $OUT
echo "=== all done $(date)"
