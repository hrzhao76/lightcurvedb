# Planner benchmark image: lightcurvedb + the scripts in tests/test_planner.
# Postgres is NOT in this image: run it next to this container (a sidecar in
# the same k8s pod, or `--network container:<postgres>` locally), so the
# Postgres version can be changed without rebuilding.
#
# Build from the repo root (the context must contain the package):
#
#   docker build -f tests/test_planner/Dockerfile \
#       --build-arg GIT_SHA=$(git rev-parse --short HEAD) -t lcdb-planner-bench .
#
# For NERSC Spin (x86_64) from an Apple Silicon Mac, add --platform linux/amd64.

FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /src
# Install lightcurvedb (non-editable) with its core dependencies
COPY pyproject.toml README.md ./
COPY lightcurvedb ./lightcurvedb
COPY mapcat ./mapcat
COPY socat ./socat
RUN pip install .

# The scripts import each other (`from common import ...`), so they run from
# their own folder
WORKDIR /app
COPY tests/test_planner/*.py tests/test_planner/scenarios.toml tests/test_planner/entrypoint.sh ./

# Non-root by default (uid 10001) for local runs. On Spin the Job runs it as
# your own uid (runAsUser), which needs nothing from the image.
# COPY keeps the checkout's modes: a clone made under umask 077 (common on
# NERSC) gives 0600 files that any uid but root cannot read, so open them up
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin bench \
    && mkdir -p /results && chown 10001:10001 /results \
    && chmod -R a+rX /app && chmod a+rx entrypoint.sh
USER 10001

ARG GIT_SHA=""
ENV LCB_GIT_SHA=${GIT_SHA} \
    LCB_URL=postgresql://postgres:password@127.0.0.1:5432/postgres \
    LCB_SCENARIOS=/app/scenarios.toml \
    LCB_OUT_DIR=/results \
    LCB_STEPS="load test write cold"

ENTRYPOINT ["/app/entrypoint.sh"]
