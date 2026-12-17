#!/usr/bin/env bash
# Start one planner benchmark run on the cluster.
#
#   IMAGE=registry.nersc.gov/<project>/lcdb-planner-bench:<tag> \
#   RUN_UID=<your NERSC uid> RUN_GID=<your NERSC gid> ./submit.sh
#
# Refreshes the ConfigMaps from ../scenarios.toml and postgres-sidecar.sh (so
# scenarios change without rebuilding the image), then creates a new Job from
# job.yaml and prints its name. Needs the lcb-results PVC (pvc.yaml) once.
#
# Optional, read from the environment:
#   NS                   namespace (default: the current kubectl context's)
#   SCENARIOS            scenarios file to send (default: ../scenarios.toml)
#   LCB_STEPS            e.g. "load test"                (job.yaml: "load test write")
#   LCB_SCENARIO         e.g. "baseline force_custom_plan"   (job.yaml: all)
#   LCB_N_OBJECT         e.g. "100 2048"                 (job.yaml: [run].n_object)
#   LCB_HOLD             "1": keep the bench container up after the run
#   LCB_COLD_SAMPLES     cold step: samples per function and case (default 5)
#   POSTGRES_EXTRA_ARGS  e.g. "-c shared_buffers=1GB"
set -euo pipefail
cd "$(dirname "$0")"

: "${IMAGE:?set IMAGE to the pushed lcdb-planner-bench image}"
# Spin only accepts your own uid and groups: `id` on a NERSC login node
: "${RUN_UID:?set RUN_UID to your NERSC uid (id -u on a NERSC login node)}"
: "${RUN_GID:?set RUN_GID to your NERSC gid (id -g on a NERSC login node)}"
NS="${NS:-$(kubectl config view --minify -o jsonpath='{..namespace}')}"
: "${NS:?set NS, or a namespace on the current kubectl context}"
SCENARIOS="${SCENARIOS:-../scenarios.toml}"

bench_env=()
for v in LCB_STEPS LCB_SCENARIO LCB_N_OBJECT LCB_HOLD LCB_COLD_SAMPLES; do
  if [[ -n "${!v+x}" ]]; then bench_env+=("${v}=${!v}"); fi
done

manifest=$(sed -e "s|__IMAGE__|${IMAGE}|g" -e "s|__UID__|${RUN_UID}|g" \
  -e "s|__GID__|${RUN_GID}|g" job.yaml)
if (( ${#bench_env[@]} )); then
  manifest=$(kubectl set env --local -f - -c bench "${bench_env[@]}" -o yaml <<<"${manifest}")
fi
if [[ -n "${POSTGRES_EXTRA_ARGS+x}" ]]; then
  manifest=$(kubectl set env --local -f - -c postgres \
    "POSTGRES_EXTRA_ARGS=${POSTGRES_EXTRA_ARGS}" -o yaml <<<"${manifest}")
fi

kubectl -n "${NS}" create configmap lcb-scenarios \
  --from-file=scenarios.toml="${SCENARIOS}" --dry-run=client -o yaml | kubectl -n "${NS}" apply -f -
kubectl -n "${NS}" create configmap lcb-scripts \
  --from-file=postgres-sidecar.sh --dry-run=client -o yaml | kubectl -n "${NS}" apply -f -

job=$(kubectl -n "${NS}" create -f - -o name <<<"${manifest}")
echo "${job}"
echo "follow:  kubectl -n ${NS} logs -f ${job} -c bench"
echo "status:  kubectl -n ${NS} get ${job}"
