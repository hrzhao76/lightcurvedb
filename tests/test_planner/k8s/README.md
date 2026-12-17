# Planner benchmark on NERSC Spin

Runs `repro_slow_lightcurve.py` (load, test), `bench_write_index.py` (write) and
`cold_cache.py` (cold) as a Kubernetes Job. The cluster is Kubernetes 1.25, which has no native sidecars, so the
pod has two ordinary containers:

| Container | Image | What it does |
|---|---|---|
| `postgres` | `postgres:18-alpine` | Data on a node-local `emptyDir`, fresh every run. Listens on `127.0.0.1` only. Stops once `bench` writes `/shared/done`. |
| `bench` | `lcdb-planner-bench` | Waits for Postgres, runs the steps, writes JSON to the `lcb-results` PVC, then writes its exit status to `/shared/done`. Mounts the Postgres data volume read-only, for the cold step. |

Nothing leaves the pod: no Service, no Ingress, no outside database. The Job succeeds
or fails with the `bench` container.

| File | |
|---|---|
| `job.yaml` | the Job; `__IMAGE__` is filled in by `submit.sh` |
| `pvc.yaml` | `lcb-results`, one folder per run |
| `postgres-sidecar.sh` | command of the `postgres` container (ConfigMap `lcb-scripts`) |
| `results-pod.yaml` | a pod to list and copy results |
| `submit.sh` | refreshes the ConfigMaps and creates a new Job |

The manifests name no namespace and no user. Set them once per shell; every command
below uses them (`submit.sh` falls back to the namespace of the current kubectl
context):

```sh
export NS=<your Spin namespace>
export RUN_UID=<your NERSC uid> RUN_GID=<your NERSC gid>   # `id` on a NERSC login node
```

Both containers run as `RUN_UID`/`RUN_GID`. Spin's admission policy only accepts
your own uid and groups (it refuses, e.g., the image's own `postgres` group 70 with
`SEC-008: user ... cannot add [70] to supplementalGroups`).

All commands run from the repo root.

## 0. Before the first run

- A kubeconfig for the Spin cluster (download it from the cluster's Rancher page),
  and `kubectl -n $NS get pods` works.
- A project on `registry.nersc.gov` you can push to, and `docker login registry.nersc.gov`.
- The pull secret `registry-nersc` in the namespace (`kubectl -n $NS get secret
  registry-nersc`). Spin needs it for every image from `registry.nersc.gov`, public
  ones too; the manifests use it (`imagePullSecrets`).

## 1. Build and push the image

Spin nodes are x86_64, so on an Apple Silicon Mac build for amd64:

```sh
export IMAGE=registry.nersc.gov/<project>/lcdb-planner-bench:$(git rev-parse --short HEAD)
docker build --platform linux/amd64 -f tests/test_planner/Dockerfile \
    --build-arg GIT_SHA=$(git rev-parse --short HEAD) -t $IMAGE .
docker push $IMAGE
```

Rebuild only when Python code changes. `scenarios.toml` is sent as a ConfigMap at
every submit, so adding or editing a scenario needs no new image.

## 2. Create the results volume (once)

```sh
kubectl -n $NS apply -f tests/test_planner/k8s/pvc.yaml
kubectl -n $NS get pvc lcb-results        # STATUS should become Bound
```

## 3. Run

`submit.sh` takes these from the environment and passes them to the Job; anything not
set keeps the value in `job.yaml`:

| Variable | Default | |
|---|---|---|
| `LCB_STEPS` | `load test write cold` | steps, in order |
| `LCB_SCENARIO` | all | space-separated scenario names, for every step |
| `LCB_N_OBJECT` | `[run].n_object` (`100`) | space-separated data sizes, e.g. `100 2048` |
| `LCB_HOLD` | `0` | `1`: stay up after the run, for `kubectl exec` |
| `POSTGRES_EXTRA_ARGS` | empty | server settings, e.g. `-c shared_buffers=1GB` |

Run these in order, one at a time. Each run starts from an empty database.

**Run 0: smoke test (a few minutes).** Checks the image pull, the quota, the PVC
permissions and the two-container shutdown, on small data:

```sh
LCB_N_OBJECT=100 LCB_STEPS="load test" LCB_SCENARIO="baseline force_custom_plan" \
    tests/test_planner/k8s/submit.sh
```

It should end with `=== done (status 0)` in the `bench` log and the Job `Complete`.
If not, see [Troubleshooting](#troubleshooting).

**Run 1: the main comparison.** Both sizes, the scenarios that still matter after the
local runs (`RESULTS_local.md`), all four steps. Locally this took about an hour;
expect longer with 2 CPU:

```sh
SET="baseline force_custom_plan no_prepare idx_source_freq_time replace_source_id_idx replace_idx_custom_plan idx_source_freq_time_at_load"
LCB_N_OBJECT="100 2048" LCB_SCENARIO="$SET" tests/test_planner/k8s/submit.sh
```

Do not drop `LCB_SCENARIO` at n=2048: all 10 scenarios need about 65 GB of disk,
more than the 40 Gi `emptyDir` (see [Disk](#disk)).

**Cold-cache follow-up (about 1.5 hours).** For the question from the first Spin
run (`RESULTS_spin.md`): with the new index, should generic plans be turned off too?
Without `idx_source_freq_time_at_load`, which needs a second hour-long load, and with
15 cold samples instead of 5:

```sh
LCB_N_OBJECT="100 2048" LCB_STEPS="load test cold" LCB_COLD_SAMPLES=15 \
    LCB_SCENARIO="baseline force_custom_plan replace_source_id_idx replace_idx_custom_plan" \
    tests/test_planner/k8s/submit.sh
```

The cold step interleaves the scenarios (one call of each in turn, in a rotating
order), so the disk's drift over minutes hits all of them alike. More samples then
work like repeats within one run.

**Runs 2-3: repeats.** Submit Run 1 again, unchanged, after the previous one has
finished. See [When to run, and how often](#when-to-run-and-how-often).

**Optional: server settings.** The image uses Postgres defaults
(`shared_buffers=128MB`). If the production settings are known, one run with them
shows whether the fix still matters there:

```sh
POSTGRES_EXTRA_ARGS="-c shared_buffers=1GB -c work_mem=16MB" \
    LCB_N_OBJECT="100 2048" LCB_SCENARIO="$SET" tests/test_planner/k8s/submit.sh
```

The `postgres` container has 4 GiB of memory, so keep `shared_buffers` well below
that. Each `read_*.json` records the settings under `server`.

## 4. Follow a run

`submit.sh` prints the Job name (`job.batch/lcb-planner-xxxxx`):

```sh
kubectl -n $NS logs -f job/lcb-planner-xxxxx -c bench      # progress
kubectl -n $NS logs job/lcb-planner-xxxxx -c postgres       # server log
kubectl -n $NS get jobs -l app=lcb-planner-bench            # all runs
```

## 5. Get the results

```sh
sed -e "s|__IMAGE__|$IMAGE|" -e "s|__UID__|$RUN_UID|" -e "s|__GID__|$RUN_GID|" \
    tests/test_planner/k8s/results-pod.yaml | kubectl -n $NS apply -f -
kubectl -n $NS exec lcb-results-reader -- ls -l /results
kubectl -n $NS cp lcb-results-reader:/results tests/test_planner/results/spin
kubectl -n $NS delete pod lcb-results-reader
```

Each run is in `results/spin/<job name>/`:
- `read_*.json`: timings, plan counts and plans for each scenario
- `write_*.json`: daily write times and index sizes
- `cold_*.json`: cold-cache calls: time, pages read from disk, read time
- `<step>.log`: logs of each step
- `run.json`: image, git sha and the `scenarios.toml` used

Make one report per run. `summarize.py` keeps only the newest file for each size and
scenario, so give it one run folder at a time:

```sh
cd tests/test_planner
../.venv/bin/python summarize.py results/spin/lcb-planner-xxxxx \
    -o results/spin/lcb-planner-xxxxx/summary.md
```

To see how much the repeats agree, put them side by side:

```sh
../.venv/bin/python compare_runs.py results/spin/lcb-planner-aaaaa results/spin/lcb-planner-bbbbb ...
```

## When to run, and how often

You do not need to pick times of day. Repeat Run 1 two or three times, on different
days if convenient:

- **Comparisons are made inside one run.** All scenarios of a run use the same node
  and disk within minutes of each other, and the write test changes the order of the
  scenarios every day. A busy neighbour slows them all alike, so the ratios hold.
  Absolute times move from run to run, so report ratios.
- **The main effect is large.** The generic plan is 5-10x slower than the custom plan.
  Neighbours on a shared node do not change that.
- **The small effects need repeats.** These are small:
  - The write costs: +1% for an index that grew with the data, +19% to +28% just
    after `CREATE INDEX`.
  - The read gap between `idx_source_freq_time` and `replace_source_id_idx`.

  Report them only if their sign and order are the same in every repeat. Locally, four runs moved fast reads (1.5-2 ms) by 20-35%, and write costs by up to 7 percentage points (`RESULTS_local.md`, run-to-run spread). If the
  repeats differ by more than the gap, write "no measurable difference".
- **Repeats on different days likely land on different nodes.** That shows whether a
  result depends on the hardware. `meta.node` in each JSON records the node; if one
  run is an outlier, check its node first.
- **Do not run two Jobs at once.** They would compete for the quota, and two pods on
  one node would slow each other.

The age of the data and its indexes matters more than the time of day:
- An index built with `CREATE INDEX` is smaller, and costs more per write until its
  pages have split.
- An index that grew with the data (`at_load = true`) shows the steady state.

`$SET` includes both.

Absolute times will be slower than on a laptop. The pod gives Postgres 2 CPU and
4 GiB, and one n=2048 database is about 3.5 GB, so reads partly come from disk.

## Cold cache on Spin

The `cold` step empties Postgres's shared buffers and the node's page cache
before every timed call, then records the time and the pages read from disk (see
"Cold cache" in [`../README.md`](../README.md)). It is the one measurement a laptop
cannot make: on a Mac, the VM's disk is cached by macOS, so "cold" pages still come
from memory.

To empty the page cache without privileges, the `bench` container reads the data
files and calls `posix_fadvise(DONTNEED)` on them:
- Both containers run as the same uid (`RUN_UID`), so the bench owns the data files
  Postgres creates and can open them.
- The `pgdata` volume is mounted read-only at `/pgvol`, and `LCB_PGDATA` points at
  the data directory.

This was tested with Docker, not yet on Spin. Check the first lines of `cold.log`:
- `OS cache: posix_fadvise`, and no `Permission denied`.
- In the per-scenario lines, `us/page` well above the 2-5 µs of a memory copy. If
  it stays that low, the node's disk is cached elsewhere (e.g. network storage),
  and only the page counts are meaningful.

The cold step reads its own counters server-wide (`pg_stat_io`), so nothing else
may use that Postgres meanwhile; in the pod nothing does.

## Disk

Space in the `pgdata` `emptyDir` (limit 40 Gi), from the local runs:

| `n_object` | Load (local) | One database | `$SET`, all steps | All 10 scenarios, all steps |
|---|---|---|---|---|
| 100 | ~30 s | 0.2 GB | ~2 GB | ~3 GB |
| 2048 | ~12 min (+14 min for `at_load`) | 3.5-4.7 GB | ~30 GB | ~65 GB |

Space use per step:
- **test:** every scenario with `setup_sql` keeps its own copy of the database.
- **write:** makes one more temporary copy per distinct database.
- Scenarios that only change settings (`force_custom_plan`, `no_prepare`) reuse the
  baseline database in both steps.

## Troubleshooting

| Symptom | Check |
|---|---|
| Pod `Pending` | `kubectl -n $NS describe pod -l job-name=<job>`. A run asks for 3 CPU, 6 GiB and up to 40 GiB of node disk; the namespace quota or the free nodes may not allow it. |
| `cold` fails with `Permission denied` under `/pgvol` | The data files are not readable by the bench user: both containers must run as the same uid (pod-level `runAsUser` in `job.yaml`). With `LCB_HOLD=1`, `ls -ln /pgvol/18/docker` should show `RUN_UID` as owner. The other steps' results are already written. |
| `ImagePullBackOff` | The image name and tag, and that the secret `registry-nersc` exists in the namespace. |
| `Permission denied` under `/results` | The storage class does not apply `fsGroup` (common with NFS). Use a storage class that does, or change the owner of the volume once from a pod that runs as root. |
| PVC stays `Pending` | The default storage class may not offer `ReadWriteMany`. Use `ReadWriteOnce` in `pvc.yaml`, and delete the reader pod before each submit. |
| `OOMKilled` | `kubectl -n $NS describe pod ...`. Lower `shared_buffers`, or raise the memory limits in `job.yaml`. |
| Pod evicted for `ephemeral-storage` | Too many scenarios for 40 Gi: use fewer scenarios, or one size per run. |
| Need to look inside | Submit with `LCB_HOLD=1`, then `kubectl -n $NS exec -it <pod> -c bench -- bash`. Delete the Job when done. |

Delete old Jobs with `kubectl -n $NS delete job <name>`. Finished Jobs are removed
after 7 days anyway, and the results stay on the PVC.
