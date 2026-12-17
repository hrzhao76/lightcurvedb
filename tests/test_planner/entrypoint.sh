#!/usr/bin/env bash
# Run the planner benchmark against the Postgres at $LCB_URL.
#
#   entrypoint.sh                 run the steps in $LCB_STEPS (load test write cold)
#   entrypoint.sh load test       run these steps
#   entrypoint.sh bash            anything else is run as a command
#
# Environment (all optional):
#   LCB_URL            Postgres server, admin user        (image: 127.0.0.1:5432)
#   LCB_SCENARIOS      scenarios TOML                     (image: /app/scenarios.toml)
#   LCB_OUT_DIR        results root                       (image: /results)
#   LCB_STEPS          default steps                      (image: "load test write cold")
#   LCB_SCENARIO       only these scenarios, space separated
#   LCB_N_OBJECT       data sizes, space separated; overrides [run].n_object
#   LCB_RUN_ID         name of this run's folder          (default: UTC time + host)
#   LCB_WAIT_SECONDS   how long to wait for Postgres      (default: 300)
#   LCB_HOLD           1: sleep at the end, to `kubectl exec` in and look around
#   LCB_DONE_FILE      write the exit status here on exit (stops the Postgres sidecar)
#   LCB_PGDATA         cold step: the server's data directory, mounted here,
#                      to empty the OS page cache with posix_fadvise
#   LCB_DROP_CACHE_CMD cold step: or a command that empties the OS page cache
#   LCB_COLD_SAMPLES   cold step: samples per function and case (default: [run])
#
# Each run writes into $LCB_OUT_DIR/$LCB_RUN_ID/: the JSON results, a log per
# step, and run.json describing the run. Exits non-zero if any step fails.
set -euo pipefail

case "${1:-}" in
  ""|load|test|write|cold) ;;
  *) exec "$@" ;;
esac

# In a pod with a Postgres sidecar (k8s < 1.29 has no native sidecars), tell
# it we are done, whatever happens, so it stops and the Job can complete
if [[ -n "${LCB_DONE_FILE:-}" ]]; then
  trap 'echo $? > "${LCB_DONE_FILE}"' EXIT
fi

steps=("$@")
[[ ${#steps[@]} -eq 0 ]] && read -r -a steps <<< "${LCB_STEPS}"

run_id="${LCB_RUN_ID:-$(date -u +%Y%m%dT%H%M%SZ)_$(hostname)}"
out="${LCB_OUT_DIR}/${run_id}"
mkdir -p "${out}"
echo "run ${run_id}: steps=${steps[*]} -> ${out}"

python - <<'EOF'
import os, sys, time
import psycopg

url, wait = os.environ["LCB_URL"], int(os.environ.get("LCB_WAIT_SECONDS", 300))
deadline = time.monotonic() + wait
while True:
    try:
        with psycopg.connect(url, connect_timeout=5) as conn:
            print("postgres ready:", conn.execute("SELECT version()").fetchone()[0])
            break
    except psycopg.OperationalError as e:
        if time.monotonic() > deadline:
            sys.exit(f"postgres not ready after {wait} s: {e}")
        time.sleep(2)
EOF

args=()
[[ -n "${LCB_SCENARIO:-}" ]] && args+=(--scenario ${LCB_SCENARIO})
n_args=()
[[ -n "${LCB_N_OBJECT:-}" ]] && n_args+=(--n-object ${LCB_N_OBJECT})

python - "${out}/run.json" "${run_id}" "${steps[*]}" <<'EOF'
import json, os, sys
path, run_id, steps = sys.argv[1:]
keys = ["LCB_GIT_SHA", "LCB_IMAGE", "LCB_NODE_NAME", "LCB_SCENARIO", "LCB_N_OBJECT",
        "LCB_COLD_SAMPLES"]
json.dump(
    {"run_id": run_id, "steps": steps.split(),
     "env": {k: os.environ.get(k) for k in keys},
     "scenarios_toml": open(os.environ["LCB_SCENARIOS"]).read()},
    open(path, "w"), indent=2,
)
EOF

# One step; for `write`, once per data size (bench_write_index.py takes one)
run_step() {
  case "$1" in
    load) python repro_slow_lightcurve.py load "${args[@]}" "${n_args[@]}" ;;
    test) python repro_slow_lightcurve.py test "${args[@]}" "${n_args[@]}" --out-dir "${out}" ;;
    cold) python cold_cache.py "${args[@]}" "${n_args[@]}" --out-dir "${out}" \
            ${LCB_COLD_SAMPLES:+--samples "${LCB_COLD_SAMPLES}"} ;;
    write)
      if [[ -z "${LCB_N_OBJECT:-}" ]]; then
        python bench_write_index.py "${args[@]}" --out-dir "${out}"
      else
        for n in ${LCB_N_OBJECT}; do
          python bench_write_index.py --n-object "${n}" "${args[@]}" --out-dir "${out}" || return 1
        done
      fi ;;
    *) echo "unknown step: $1 (load, test, write, cold)" >&2; return 2 ;;
  esac
}

status=0
for step in "${steps[@]}"; do
  echo "=== step ${step} ($(date -u +%H:%M:%S))"
  if ! run_step "${step}" 2>&1 | tee "${out}/${step}.log"; then
    echo "step ${step} FAILED" >&2
    status=1
    break  # later steps need the earlier ones
  fi
done

echo "=== done (status ${status}); results in ${out}"
ls -l "${out}"
if [[ "${LCB_HOLD:-0}" == "1" ]]; then
  echo "LCB_HOLD=1: sleeping; kill the pod when done"
  sleep infinity
fi
exit "${status}"
