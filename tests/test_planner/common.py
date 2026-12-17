"""
Shared pieces of the planner benchmarks: scenarios, database names, results.

Databases on the server, for one n_object and one version of the repo schema:

    lcb_n{N}_{data}            the loaded data, frozen (read-only, fixed statistics)
    lcb_n{N}_{data}_{setup}    a copy of it with one scenario's setup_sql applied

{data} is a fingerprint of the repo's Postgres schema and of DATA_VERSION, so a
change to either loads fresh data instead of testing a stale table. {setup} is a
fingerprint of a scenario's setup_sql, so editing a scenario rebuilds its copy.
"""

import datetime
import hashlib
import inspect
import json
import os
import platform
import socket
import subprocess
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg_pool import AsyncConnectionPool

import lightcurvedb.storage.postgres.schema as pg_schema
from lightcurvedb.models.instrument import Instrument

HERE = Path(__file__).resolve().parent
DEFAULT_URL = os.environ.get(
    "LCB_URL", "postgresql://postgres:password@127.0.0.1:5544/postgres"
)
DEFAULT_SCENARIOS = Path(os.environ.get("LCB_SCENARIOS", HERE / "scenarios.toml"))
DEFAULT_OUT_DIR = os.environ.get("LCB_OUT_DIR")  # unset: print only, no JSON
# Cold-cache step: how to empty the OS page cache (see CacheDropper)
DROP_CACHE_CMD = os.environ.get("LCB_DROP_CACHE_CMD")
PGDATA = os.environ.get("LCB_PGDATA")

# Bump when the generated data changes (number of days, instruments, seeds...)
DATA_VERSION = 1
DAYS = 365
INSTRUMENTS = [
    Instrument(
        frequency=f, module=f"i{m}", telescope="lat", instrument="latr", details={}
    )
    for m in range(1, 14)
    for f in ([90, 150] if m <= 8 else [220, 280] if m <= 12 else [30, 40])
]


def _fingerprint(text: str, n: int = 8) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:n]


DATA_FINGERPRINT = _fingerprint(f"{DATA_VERSION}\n{inspect.getsource(pg_schema)}")


def data_db(n_object: int) -> str:
    return f"lcb_n{n_object}_{DATA_FINGERPRINT}"


# --------------------------------------------------------------------------- #
# Scenarios
# --------------------------------------------------------------------------- #


@dataclass
class Scenario:
    name: str
    description: str = ""
    # Run once on a copy of the data, e.g. CREATE INDEX / CREATE STATISTICS
    setup_sql: list[str] = field(default_factory=list)
    # ANALYZE after setup_sql. Needed for CREATE STATISTICS; leave it off
    # otherwise, so the copy keeps exactly the statistics of the original.
    analyze: bool = False
    # Session settings, sent as `-c name=value` when connecting
    settings: dict[str, str] = field(default_factory=dict)
    # psycopg prepare_threshold: an int, or "none" to never prepare
    prepare_threshold: int | str = 5
    # Run setup_sql on the empty tables and load the data afterwards, instead
    # of applying it to a copy of the loaded data. The indexes then grow day by
    # day, as in production, instead of being built packed in one go. Costs a
    # full load of its own.
    at_load: bool = False

    def db(self, n_object: int) -> str:
        if not self.setup_sql:
            return data_db(n_object)
        setup = "\n".join(self.setup_sql) + f"\nanalyze={self.analyze}"
        if self.at_load:  # only then, so existing names stay the same
            setup += "\nat_load=True"
        return f"{data_db(n_object)}_{_fingerprint(setup)}"

    def connect_kwargs(self) -> dict:
        kwargs: dict = {}
        if self.settings:
            kwargs["options"] = " ".join(
                f"-c {k}={v}" for k, v in self.settings.items()
            )
        threshold = self.prepare_threshold
        kwargs["prepare_threshold"] = (
            None if str(threshold).lower() == "none" else int(threshold)
        )
        return kwargs


@dataclass
class Config:
    n_object: list[int]
    calls: int
    fast_calls: int
    repeats: int
    n_sources: int
    write_days: int
    write_mode: str
    cold_samples: int
    scenarios: list[Scenario]

    def pick(self, names: list[str] | None) -> list[Scenario]:
        if not names:
            return self.scenarios
        by_name = {s.name: s for s in self.scenarios}
        unknown = [n for n in names if n not in by_name]
        if unknown:
            raise SystemExit(f"Unknown scenario(s) {unknown}; known: {list(by_name)}")
        return [by_name[n] for n in names]


def load_config(path: Path) -> Config:
    raw = tomllib.loads(Path(path).read_text())
    run = raw.get("run", {})
    scenarios = [Scenario(**s) for s in raw.get("scenario", [])]
    names = [s.name for s in scenarios]
    if len(set(names)) != len(names):
        raise SystemExit(f"Duplicate scenario names in {path}: {names}")
    return Config(
        n_object=run.get("n_object", [100]),
        calls=run.get("calls", 16),
        fast_calls=run.get("fast_calls", 10),
        repeats=run.get("repeats", 3),
        n_sources=run.get("n_sources", 1),
        write_days=run.get("write_days", 20),
        write_mode=run.get("write_mode", "json"),
        cold_samples=run.get("cold_samples", 5),
        scenarios=scenarios,
    )


# --------------------------------------------------------------------------- #
# Database helpers
# --------------------------------------------------------------------------- #


def one_connection(url, **kwargs):
    """A one-connection pool, so every call counts toward the same plan switch."""
    return AsyncConnectionPool(url, min_size=1, max_size=1, open=False, kwargs=kwargs)


def db_url(url: str, dbname: str) -> str:
    return make_conninfo(url, dbname=dbname)


def db_exists(admin, name):
    return admin.execute(
        "SELECT 1 FROM pg_database WHERE datname = %s", (name,)
    ).fetchone()


def freeze(url, analyze=True):
    """Fix the table contents (and statistics), then make the database read-only."""
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("ALTER TABLE flux_measurements SET (autovacuum_enabled = false)")
        conn.execute("VACUUM (FREEZE, ANALYZE)" if analyze else "VACUUM (FREEZE)")
        db = conn.info.dbname
        conn.execute(f"ALTER DATABASE {db} SET default_transaction_read_only = on")


def build_scenario_db(admin, url, scenario: Scenario, n_object: int):
    """Copy the frozen data and apply the scenario's setup_sql, once."""
    name = scenario.db(n_object)
    if not scenario.setup_sql or scenario.at_load or db_exists(admin, name):
        return
    tmp = f"{name}_tmp"
    admin.execute(f"DROP DATABASE IF EXISTS {tmp}")
    # file_copy: copy the files as they are, statistics included
    admin.execute(
        f"CREATE DATABASE {tmp} TEMPLATE {data_db(n_object)} STRATEGY file_copy"
    )
    tmp_url = db_url(url, tmp)
    with psycopg.connect(tmp_url, autocommit=True) as conn:
        for statement in scenario.setup_sql:
            conn.execute(statement)
    freeze(tmp_url, analyze=scenario.analyze)
    note = f"scenario {scenario.name}: " + "; ".join(scenario.setup_sql)
    admin.execute(
        sql.SQL("COMMENT ON DATABASE {} IS {}").format(
            sql.Identifier(tmp), sql.Literal(note)
        )
    )
    admin.execute(f"ALTER DATABASE {tmp} RENAME TO {name}")
    print(f"[{name}] built for scenario {scenario.name}", flush=True)


def flux_relation_sizes(conn) -> dict[str, int]:
    rows = conn.execute(
        "SELECT c.relname, pg_relation_size(c.oid) FROM pg_class c "
        "WHERE c.oid = 'flux_measurements'::regclass OR c.oid IN "
        "(SELECT indexrelid FROM pg_index WHERE indrelid = 'flux_measurements'::regclass) "
        "ORDER BY 1"
    ).fetchall()
    return dict(rows)


def server_info(conn) -> dict:
    settings = conn.execute(
        "SELECT name, setting FROM pg_settings WHERE name IN "
        "('shared_buffers', 'work_mem', 'effective_cache_size', 'random_page_cost', "
        "'jit', 'max_parallel_workers_per_gather', 'plan_cache_mode', "
        "'default_statistics_target')"
    ).fetchall()
    return {
        "version": conn.execute("SELECT version()").fetchone()[0],
        "settings": dict(settings),
    }


class CacheDropper:
    """Empty Postgres's shared buffers and, if possible, the OS page cache.

    Shared buffers: pg_buffercache_evict_all() (PG 17+, superuser), always.
    OS page cache, the first that is set:
      drop_cmd  a shell command, e.g. one that writes 3 to
                /proc/sys/vm/drop_caches in a privileged container (laptop)
      pgdata    the server's data directory as this process sees it: every file
                of the database is fsynced and posix_fadvise(DONTNEED)ed
                (Kubernetes: the data volume mounted read-only in this container)
    With neither, the OS cache is kept: "cold" then means "not in shared
    buffers", and reads may still come from memory.
    """

    def __init__(self, admin_url, drop_cmd=DROP_CACHE_CMD, pgdata=PGDATA):
        self.drop_cmd = drop_cmd
        self.pgdata = Path(pgdata) if pgdata else None
        if drop_cmd:
            self.os_cache = "drop_caches command"
        elif pgdata:
            if not hasattr(os, "posix_fadvise"):
                raise SystemExit("LCB_PGDATA needs Linux (posix_fadvise)")
            self.os_cache = "posix_fadvise"
        else:
            self.os_cache = "kept"
        # One connection for the whole run: connecting and disconnecting would
        # read catalog pages and add them to the server-wide counters
        self.admin = psycopg.connect(admin_url, autocommit=True)
        self.admin.execute("CREATE EXTENSION IF NOT EXISTS pg_buffercache")
        self._dirs: dict[str, Path] = {}

    def close(self):
        self.admin.close()

    def _db_dir(self, dbname) -> Path:
        if dbname not in self._dirs:
            (oid,) = self.admin.execute(
                "SELECT oid FROM pg_database WHERE datname = %s", (dbname,)
            ).fetchone()
            path = self.pgdata / "base" / str(oid)
            if not path.is_dir():
                raise SystemExit(f"{path} not found: is LCB_PGDATA the data directory?")
            self._dirs[dbname] = path
        return self._dirs[dbname]

    def drop(self, dbname: str) -> None:
        # First shared buffers: evicting writes dirty buffers to the OS
        self.admin.execute("SELECT pg_buffercache_evict_all()")
        if self.pgdata:
            for f in self._db_dir(dbname).iterdir():
                fd = os.open(f, os.O_RDONLY)
                try:
                    os.fsync(fd)  # DONTNEED keeps dirty pages
                    os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
                finally:
                    os.close(fd)
        if self.drop_cmd:
            subprocess.run(self.drop_cmd, shell=True, check=True)
        # Publish this connection's own counters now, not during a measurement
        self.admin.execute("SELECT pg_stat_force_next_flush()")

    def io(self) -> tuple[int, float, int]:
        """Server-wide reads, read time (ms) and buffer hits of relations by
        client backends and parallel workers, as published so far."""
        self.admin.execute("SELECT pg_stat_clear_snapshot()")
        reads, read_ms, hits = self.admin.execute(
            "SELECT coalesce(sum(reads), 0), coalesce(sum(read_time), 0),"
            " coalesce(sum(hits), 0) FROM pg_stat_io"
            " WHERE object = 'relation'"
            " AND backend_type IN ('client backend', 'background worker')"
        ).fetchone()
        return int(reads), float(read_ms), int(hits)


# --------------------------------------------------------------------------- #
# Results
# --------------------------------------------------------------------------- #


def host_label() -> str:
    """LCB_HOST if set; the pod or container name inside a container; else
    "local", so a laptop's hostname never lands in a result file."""
    if os.environ.get("LCB_HOST"):
        return os.environ["LCB_HOST"]
    if os.environ.get("KUBERNETES_SERVICE_HOST") or Path("/.dockerenv").exists():
        return socket.gethostname()
    return "local"


def run_metadata() -> dict:
    try:
        sha = subprocess.run(
            ["git", "-C", str(HERE), "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=5,
        ).stdout.strip() or None  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        sha = None
    return {
        "started_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "host": host_label(),
        "machine": platform.machine(),
        "cpus": os.cpu_count(),
        "python": platform.python_version(),
        "git_sha": os.environ.get("LCB_GIT_SHA") or sha,
        "image": os.environ.get("LCB_IMAGE"),
        "node": os.environ.get("LCB_NODE_NAME"),
        "data_fingerprint": DATA_FINGERPRINT,
    }


def write_result(out_dir: str | None, kind: str, result: dict) -> None:
    if not out_dir:
        return
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    name = result.get("scenario", "all")
    path = out / f"{kind}_n{result['n_object']}_{name}_{stamp}.json"
    path.write_text(json.dumps(result, indent=2, default=str))
    print(f"  -> {path}", flush=True)
