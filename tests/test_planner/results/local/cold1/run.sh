#!/usr/bin/env bash
# Cold-cache step on the databases of runs 1-2. Needs a privileged helper
# container to empty the VM's page cache:
#   docker run -d --name lc_dropper --privileged --entrypoint sleep postgres:18-alpine infinity
set -euo pipefail
cd "$(dirname "$0")/../../.."
OUT=results/local/cold1
PY=../.venv/bin/python
SC="baseline force_custom_plan no_prepare idx_source_freq_time replace_source_id_idx idx_source_freq_time_at_load"
export LCB_DROP_CACHE_CMD="docker exec lc_dropper sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches'"
echo "=== cold $(date)"; $PY cold_cache.py --n-object 100 2048 --scenario $SC --out-dir $OUT
echo "=== all done $(date)"
