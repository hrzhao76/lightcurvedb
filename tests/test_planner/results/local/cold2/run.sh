#!/usr/bin/env bash
# Laptop version of the Spin cold-cache follow-up (databases from runs 1-2).
# The cold step needs a privileged helper to empty the VM's page cache.
set -euo pipefail
cd "$(dirname "$0")/../../.."
OUT=results/local/cold2
PY=../.venv/bin/python
SC="baseline force_custom_plan replace_source_id_idx replace_idx_custom_plan"
docker rm -f lc_dropper >/dev/null 2>&1 || true
docker run -d --name lc_dropper --privileged --entrypoint sleep postgres:18-alpine infinity >/dev/null
trap 'docker rm -f lc_dropper >/dev/null' EXIT
export LCB_DROP_CACHE_CMD="docker exec lc_dropper sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches'"
# echo "=== test $(date)"; $PY repro_slow_lightcurve.py test --n-object 100 2048 --scenario $SC --out-dir $OUT
echo "=== cold $(date)"; $PY cold_cache.py --n-object 100 2048 --scenario $SC --samples 15 --out-dir $OUT
echo "=== all done $(date)"
