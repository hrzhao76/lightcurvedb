"""
Single-writer Parquet storage for maps, processing results and observation links.

Each record type has its own file. Parent references are checked on writes
and identify the dependent rows to remove when a parent is deleted.
"""

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from operator import itemgetter
from pathlib import Path
from typing import Any
from uuid import UUID

import pandas as pd

from lightcurvedb.models.exceptions import CatalogConflict
from lightcurvedb.models.mapcat import MAP_TABLES, PLANET_KEY, MapRecord
from lightcurvedb.storage.map_queries import MapQueries, map_values
from lightcurvedb.storage.parquet.table import (
    catalog_paths,
    delete_rows,
    query_tables,
    read_frame,
    save_rows,
    setup_table,
)
from lightcurvedb.storage.prototype.maps import ProvidesMapStorage

MAP_KEYS = dict(MAP_TABLES.values())

# Each child's foreign key columns are listed in the parent's primary key order.
MAP_PARENTS: dict[str, dict[tuple[str, ...], str]] = {
    "planet_map_fits": {PLANET_KEY: "planet_map"},
    "time_domain_processing": {
        ("map_id",): "depth_one_maps",
        ("coadd_id",): "depth_one_coadds",
    },
    "depth_one_pointing_residuals": {("map_id",): "depth_one_maps"},
    "pipeline_information": {("map_id",): "depth_one_maps"},
    "depth_one_sky_coverage": {("map_id",): "depth_one_maps"},
    "link_depth_one_map_to_coadd": {
        ("map_id",): "depth_one_maps",
        ("coadd_id",): "depth_one_coadds",
    },
    "link_tod_to_depth_one_map": {
        ("tod_id",): "tod_depth_one",
        ("map_id",): "depth_one_maps",
    },
    "link_atomic_map_to_coadd": {
        ("atomic_map_id",): "atomic_maps",
        ("coadd_id",): "atomic_map_coadds",
    },
    "link_coadd_map_to_coadd": {
        ("parent_coadd_id",): "atomic_map_coadds",
        ("child_coadd_id",): "atomic_map_coadds",
    },
}
UNIQUE_COLUMNS = {
    "depth_one_maps": ("map_name", "map_path"),
    "time_domain_processing": ("map_id", "coadd_id"),
    "depth_one_pointing_residuals": ("map_id",),
}


def map_parameter(value: object) -> object:
    """
    Encode UUIDs as strings, timestamps in UTC and structured fields as JSON.

    Naive timestamps are interpreted as UTC. Other scalar values pass through.
    """
    if isinstance(value, UUID):
        return str(value)

    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    if isinstance(value, (dict, list)):
        return json.dumps(value, allow_nan=False)

    return value


def map_row(record: MapRecord) -> dict[str, Any]:
    """Encode the record's fields for its Parquet file."""
    return {name: map_parameter(value) for name, value in map_values(record).items()}


class PandasMapStorage(MapQueries, ProvidesMapStorage):
    """
    Store typed map catalog records in local Parquet files.

    Parameters
    ----------
    path : Path
        File for depth-one maps. Related files use their table names in the
        same directory. All primary keys are stored as ordinary columns.
    """

    marker = "?"

    def __init__(self, path: Path) -> None:
        self.path = path
        self.paths = catalog_paths(path, "depth_one_maps", MAP_KEYS)

    async def setup(self) -> None:
        """Create missing map catalog files with the column types of their models."""
        for model, (name, _) in MAP_TABLES.items():
            await setup_table(self.paths[name], model)

    async def read_rows(
        self, statement: str, parameters: Sequence[object]
    ) -> list[dict[str, Any]]:
        """Run a map selection with parameters encoded in the stored field types."""
        values = [map_parameter(value) for value in parameters]
        return await query_tables(self.paths, statement, values)

    async def primary_keys(self, table: str) -> pd.Index:
        """
        Read the key columns used for record and parent lookups.

        Returns
        -------
        pandas.Index
            Scalar keys, or a MultiIndex in the model's declared composite-key order.
        """
        columns = list(MAP_KEYS[table])
        frame = await read_frame(self.paths[table], columns=columns)
        return frame.set_index(columns).index

    async def validate_row(
        self, model: type[MapRecord], row: dict[str, Any]
    ) -> MapRecord:
        """
        Check parent references and construct a typed record from the Parquet fields.
        """
        table, _ = MAP_TABLES[model]
        for columns, parent in MAP_PARENTS.get(table, {}).items():
            target = itemgetter(*columns)(row)
            if target is not None and target not in await self.primary_keys(parent):
                raise CatalogConflict(f"Unknown {parent} referenced by {table}")

        return self.record(model, row)

    async def create(self, record: MapRecord) -> MapRecord:
        """
        Insert a map record and return it with its stored identifier.

        An omitted integer key is one greater than the largest stored key,
        starting at one for an empty table.

        Raises
        ------
        CatalogConflict
            If a key or unique value already exists, or a parent is missing.
        """
        model = type(record)
        table, keys = MAP_TABLES[model]
        row = map_row(record)

        if len(keys) == 1 and row[keys[0]] is None:
            row[keys[0]] = max(await self.primary_keys(table), default=0) + 1

        stored = await self.validate_row(model, row)
        await save_rows(
            self.paths[table], [row], keys=keys, unique=UNIQUE_COLUMNS.get(table, ())
        )
        return stored

    async def update(self, record: MapRecord) -> MapRecord:
        """
        Replace and return the record identified by its primary key.

        Raises
        ------
        KeyError
            If the record to replace is missing.
        CatalogConflict
            If a unique value belongs to another row, or a parent is missing.
        """
        model = type(record)
        table, keys = MAP_TABLES[model]
        row = map_row(record)

        identifier = itemgetter(*keys)(row)
        if identifier not in await self.primary_keys(table):
            raise KeyError(identifier)

        stored = await self.validate_row(model, row)
        await save_rows(
            self.paths[table],
            [row],
            keys=keys,
            replace=True,
            unique=UNIQUE_COLUMNS.get(table, ()),
        )
        return stored

    async def delete(self, model: type[MapRecord], **key: UUID | str | int) -> None:
        """
        Delete a map record and the rows that reference it.

        Parameters
        ----------
        model : type of MapRecord
            Model identifying the table to delete from.
        **key : UUID, str or int
            All primary key fields of the record, supplied by name.

        Raises
        ------
        ValueError
            If the supplied fields differ from the model's primary key.
        KeyError
            If no record matches the supplied key.
        """
        table, keys = MAP_TABLES[model]
        if set(key) != set(keys):
            raise ValueError(f"Supply the primary key {keys}")

        values = {
            column: str(value) if isinstance(value, UUID) else value
            for column, value in key.items()
        }
        if not await delete_rows(self.paths[table], **values):
            raise KeyError(key)

        primary_key = [values[column] for column in keys]
        for child, parents in MAP_PARENTS.items():
            for columns, parent in parents.items():
                if parent == table:
                    references = dict(zip(columns, primary_key, strict=True))
                    await delete_rows(self.paths[child], **references)
