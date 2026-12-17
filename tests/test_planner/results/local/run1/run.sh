#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../.."
OUT=results/local/run1
PY=../.venv/bin/python
echo "=== load $(date)";  $PY repro_slow_lightcurve.py load --n-object 100 2048
echo "=== test $(date)";  $PY repro_slow_lightcurve.py test --n-object 100 2048 --out-dir $OUT
echo "=== write n100 $(date)";  $PY bench_write_index.py --n-object 100 --out-dir $OUT
echo "=== write n2048 $(date)"; $PY bench_write_index.py --n-object 2048 --out-dir $OUT
echo "=== all done $(date)"
