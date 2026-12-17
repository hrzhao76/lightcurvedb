#!/bin/sh
# Command of the Postgres container in the benchmark pod.
#
# Kubernetes 1.25 has no native sidecars: a Job pod only completes when every
# container has exited. So run Postgres until the bench container writes its
# exit status to $DONE_FILE, then stop Postgres cleanly and exit 0. The bench
# container's own exit status decides whether the Job succeeded.
#
# Postgres listens on 127.0.0.1 only: nothing outside the pod can reach it,
# which is why trust authentication is acceptable here.
set -u
DONE_FILE="${DONE_FILE:-/shared/done}"

# shellcheck disable=SC2086  # POSTGRES_EXTRA_ARGS is a list of -c options
docker-entrypoint.sh postgres -c listen_addresses=127.0.0.1 ${POSTGRES_EXTRA_ARGS:-} &
pid=$!

while [ ! -f "${DONE_FILE}" ]; do
  if ! kill -0 "${pid}" 2>/dev/null; then
    wait "${pid}"
    status=$?
    echo "postgres exited by itself (status ${status})" >&2
    exit "${status}"
  fi
  sleep 2
done

echo "bench finished with status $(cat "${DONE_FILE}"); stopping postgres"
kill -INT "${pid}"  # fast shutdown
wait "${pid}"
exit 0
