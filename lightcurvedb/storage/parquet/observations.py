"""Read and rewrite the flux or cutout file for a source."""

from collections.abc import Iterator, Sequence
from pathlib import Path
from uuid import UUID

import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from asyncer import asyncify

from lightcurvedb.models import Cutout, FluxMeasurement
from lightcurvedb.models.flags import (
    CATALOG_ASSIGNMENTS,
    REVIEW_ASSIGNMENTS,
    PhotometryAssignment,
)


def read_observations(path: Path, filters: pc.Expression | None = None) -> list[dict]:
    """Read observation records, including nested metadata and cutout pixels."""
    if not path.exists():
        return []
    return pq.read_table(path, filters=filters, partitioning=None).to_pylist()


def write_observations(path: Path, rows: list[dict]) -> None:
    """Rewrite a source file, preserving the measurement index and storage types."""
    if not rows:
        path.unlink(missing_ok=True)
        return

    frame = pd.DataFrame(rows).set_index("measurement_id")
    frame = frame.astype(
        {
            "source_id": "string",
            "assignment": "int64",
            "flags": "uint32",
            "flag_overrides": "uint32",
        }
    )
    # Use the original values so a measured NaN stays distinct from a null.
    table = pa.Table.from_pylist(rows, schema=pa.Schema.from_pandas(frame))
    pq.write_table(table, path)


@asyncify
def append_observations(
    directory: Path, observations: Sequence[FluxMeasurement | Cutout]
) -> None:
    """Append measurements or cutouts to their current source files."""
    by_source = {}
    for observation in observations:
        row = observation.model_dump()
        row["measurement_id"] = str(observation.measurement_id)
        if observation.source_id is not None:
            row["source_id"] = str(observation.source_id)
        by_source.setdefault(row["source_id"], []).append(row)

    for source_id, rows in by_source.items():
        path = directory / f"{source_id}.parquet"
        write_observations(path, read_observations(path) + rows)


def select_observations(
    directory: Path,
    *,
    source_id: UUID | None = None,
    measurement_id: UUID | None = None,
    unassigned: bool = False,
) -> list[dict]:
    """Read a source file directly or look up a measurement across files by ID."""
    states = REVIEW_ASSIGNMENTS if unassigned else CATALOG_ASSIGNMENTS
    selection = pc.field("assignment").isin(states)
    if measurement_id is not None:
        selection &= pc.field("measurement_id") == str(measurement_id)
    if source_id is not None:
        return read_observations(directory / f"{source_id}.parquet", selection)
    rows = []
    for path in directory.glob("*.parquet"):
        rows.extend(read_observations(path, selection))
    return rows


def measurement_files(
    directory: Path, key: str
) -> Iterator[tuple[Path, list[dict], list[dict]]]:
    """Yield the source file, its rows and the records with the requested ID."""
    for path in directory.glob("*.parquet"):
        rows = read_observations(path)
        matches = [row for row in rows if row["measurement_id"] == key]
        if matches:
            yield path, rows, matches


@asyncify
def has_observations(path: Path) -> bool:
    """Check for any observations before deleting their source."""
    return path.exists() and pq.read_metadata(path).num_rows > 0


@asyncify
def move_pending(directory: Path, source_id: UUID, target_source_id: UUID) -> None:
    """Move pending observations into the target source's file."""
    if source_id == target_source_id:
        return

    source = directory / f"{source_id}.parquet"
    target = directory / f"{target_source_id}.parquet"
    rows = read_observations(source)
    pending, remaining = [], []
    for row in rows:
        if row["assignment"] == PhotometryAssignment.UNASSIGNED:
            pending.append(row | {"source_id": str(target_source_id)})
        else:
            remaining.append(row)

    if pending:
        write_observations(target, read_observations(target) + pending)
        write_observations(source, remaining)
