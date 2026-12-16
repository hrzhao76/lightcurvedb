"""
Parquet file operations shared by the source and map storage providers.

The sources frame uses the string source_id as its pandas index. Related
source tables and all map tables keep their keys in ordinary columns.
"""

from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from asyncer import asyncify
from pydantic import BaseModel

from lightcurvedb.models.exceptions import CatalogConflict


def catalog_paths(path: Path, primary: str, tables: Iterable[str]) -> dict[str, Path]:
    """
    Locate the primary catalog file and its sibling tables.

    Parameters
    ----------
    path : Path
        Configured path of the primary file.
    primary : str
        Table stored at that path.
    tables : iterable of str
        Table names in the catalog, including the primary table.

    Returns
    -------
    dict of str to Path
        File for each table. Sibling files are named after their table.

    Raises
    ------
    ValueError
        If two tables would use the same filename, ignoring case.
    """
    files = {
        name: path if name == primary else path.with_name(f"{name}.parquet")
        for name in tables
    }

    if len({file.name.casefold() for file in files.values()}) != len(files):
        raise ValueError(f"{path} is already the path of another catalog table")

    return files


@asyncify
def setup_table(
    path: Path, model: type[BaseModel], *, index: str | None = None
) -> None:
    """
    Create an empty catalog file if it does not already exist.

    Parameters
    ----------
    path : Path
        Destination of the Parquet file.
    model : type of BaseModel
        Record model defining the columns. Timestamps use UTC microseconds.
        UUIDs and serialized metadata use string columns.
    index : str, optional
        Column to use as the pandas index. By default all fields are columns.
    """
    if path.exists():
        return

    columns = {}
    for name, field in model.model_fields.items():
        if field.annotation in (int, int | None):
            dtype = pa.int64()
        elif field.annotation in (float, float | None):
            dtype = pa.float64()
        elif field.annotation in (bool, bool | None):
            dtype = pa.bool_()
        elif field.annotation in (datetime, datetime | None):
            dtype = pa.timestamp("us", tz="UTC")
        else:
            dtype = pa.string()

        columns[name] = pd.Series(dtype=pd.ArrowDtype(dtype))

    frame = pd.DataFrame(columns)
    if index is not None:
        frame = frame.set_index(index)

    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(path, index=index is not None)


@asyncify
def read_frame(
    path: Path,
    *,
    columns: list[str] | None = None,
    filters: pc.Expression | None = None,
) -> pd.DataFrame:
    """
    Read catalog columns with their stored index and nullable Arrow types.

    Parameters
    ----------
    path : Path
        Catalog file to read.
    columns : list of str, optional
        Columns to load. By default, read the complete record.
    filters : pyarrow.compute.Expression, optional
        Select rows using the stored columns, including the source index.

    Returns
    -------
    pandas.DataFrame
        The selected columns in file row order.
    """
    table = pq.read_table(
        path,
        columns=columns,
        filters=filters,
        use_pandas_metadata=True,
        partitioning=None,
    )
    return table.to_pandas(types_mapper=pd.ArrowDtype)


@asyncify
def save_rows(
    path: Path,
    rows: list[dict[str, Any]],
    *,
    keys: tuple[str, ...] = (),
    replace: bool = False,
    unique: tuple[str, ...] = (),
) -> None:
    """
    Append complete records to a catalog file or replace them by key.

    Parameters
    ----------
    path : Path
        Catalog file created by setup_table.
    rows : list of dict
        Records serialized to the file's column names and types.
    keys : tuple of str, optional
        Primary key columns of a flat file. Omit for the indexed sources file.
    replace : bool, optional
        Replace an existing row for each input key. The default appends rows.
    unique : tuple of str, optional
        Columns whose non-null values must each be unique.

    Raises
    ------
    KeyError
        If a key to replace is missing.
    CatalogConflict
        If a primary key or a value in a unique column is duplicated.
    """
    if not rows:
        return

    stored = pq.ParquetFile(path).read()
    frame = stored.to_pandas(types_mapper=pd.ArrowDtype)

    # Arrow preserves the difference between a measured NaN and a missing value.
    batch = pa.Table.from_pylist(rows, schema=stored.schema)
    incoming = batch.to_pandas(types_mapper=pd.ArrowDtype)

    if keys:
        frame = frame.set_index(list(keys), drop=False)
        incoming = incoming.set_index(list(keys), drop=False)

    if replace:
        frame = frame.drop(incoming.index)
    frame = pd.concat([frame, incoming])

    if not frame.index.is_unique:
        raise CatalogConflict(f"Duplicate key in {path.name}")
    for column in unique:
        if not frame[column].dropna().is_unique:
            raise CatalogConflict(f"Duplicate {column} in {path.name}")

    frame.to_parquet(path, index=not keys)


@asyncify
def delete_rows(path: Path, **fields: str | int) -> bool:
    """
    Delete rows in a flat catalog file that match every supplied field.

    Parameters
    ----------
    path : Path
        Catalog file with its keys stored as columns.
    **fields : str or int
        Column names and the values to match.

    Returns
    -------
    bool
        True if at least one row was deleted.

    Raises
    ------
    ValueError
        If no fields were supplied.
    KeyError
        If a field is missing from the file.
    """
    if not fields:
        raise ValueError("Supply at least one field to delete matching rows")

    frame = pd.read_parquet(path, dtype_backend="pyarrow")
    matches = pd.Series(True, index=frame.index)
    for column, value in fields.items():
        matches &= frame[column].eq(value).fillna(False)

    if not matches.any():
        return False

    frame.loc[~matches].to_parquet(path, index=False)
    return True


@asyncify
def query_tables(
    paths: Mapping[str, Path], statement: str, parameters: Sequence[object]
) -> list[dict[str, Any]]:
    """
    Read catalog rows with a parameterized DuckDB query in UTC.

    Parameters
    ----------
    paths : mapping of str to Path
        Catalog files keyed by their table names in the query.
    statement : str
        SQL selection using positional placeholders.
    parameters : sequence
        Bound values in placeholder order.

    Returns
    -------
    list of dict
        Matching rows keyed by the selected column names.
    """
    with duckdb.connect() as db:
        db.execute("SET TimeZone = 'UTC'")
        for name, path in paths.items():
            db.read_parquet(str(path)).create_view(name)

        return db.sql(statement, params=parameters).to_arrow_table().to_pylist()
