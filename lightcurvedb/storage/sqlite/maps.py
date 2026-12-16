"""Map metadata stored in the backend's SQLite database."""

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from lightcurvedb.models.mapcat import MAP_TABLES, MapRecord
from lightcurvedb.storage.map_queries import MapQueries, map_values
from lightcurvedb.storage.sqlite.catalog_schema import MAP_CATALOG
from lightcurvedb.storage.sqlite.connection import SQLiteConnection


def map_parameter(value: object) -> object:
    """Store timestamps in UTC, UUIDs as text and structured fields as JSON."""
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC).isoformat(" ", timespec="microseconds")

    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, (dict, list)):
        return json.dumps(value, allow_nan=False)

    return value


class SQLiteMapStorage(MapQueries):
    """Store map records and their observation links on the backend connection."""

    marker = "?"

    def __init__(self, connection: SQLiteConnection) -> None:
        self.connection = connection

    async def setup(self) -> None:
        """Create the map tables, indexes and foreign key relationships."""
        await self.connection.create_schema(MAP_CATALOG)

    async def read_rows(
        self, statement: str, parameters: Sequence[object]
    ) -> list[dict[str, Any]]:
        values = tuple(map_parameter(value) for value in parameters)

        async with self.connection.transaction(write=False) as db:
            rows = db.execute(statement, values)
            return [dict(row) for row in rows]

    async def create(self, record: MapRecord) -> MapRecord:
        """Insert a map record and return it with its stored primary key."""
        table, _ = MAP_TABLES[type(record)]
        values = {
            name: map_parameter(value) for name, value in map_values(record).items()
        }

        columns = ", ".join(f'"{name}"' for name in values)
        markers = ", ".join(f":{name}" for name in values)

        async with self.connection.transaction() as db:
            row = db.execute(
                f'INSERT INTO "{table}" ({columns}) VALUES ({markers}) RETURNING *',
                values,
            ).fetchone()
            return self.record(type(record), dict(row))

    async def update(self, record: MapRecord) -> MapRecord:
        """Replace the non-key fields of a map record and return the stored row."""
        table, key = MAP_TABLES[type(record)]
        values = {
            name: map_parameter(value) for name, value in map_values(record).items()
        }

        changes = [name for name in values if name not in key]
        if not changes:
            return await self.get(type(record), **dict(record))

        assignments = ", ".join(f'"{name}" = :{name}' for name in changes)
        where = " AND ".join(f'"{name}" = :{name}' for name in key)

        async with self.connection.transaction() as db:
            row = db.execute(
                f'UPDATE "{table}" SET {assignments} WHERE {where} RETURNING *', values
            ).fetchone()
            if row is None:
                raise KeyError(tuple(values[k] for k in key))

            return self.record(type(record), dict(row))

    async def delete(self, model: type[MapRecord], **key: UUID | str | int) -> None:
        """Delete a record by its complete primary key and cascade to linked rows."""
        table, primary_key = MAP_TABLES[model]
        if key.keys() != set(primary_key):
            raise ValueError(f"Supply the primary key {primary_key}")

        where = " AND ".join(f'"{name}" = ?' for name in key)

        async with self.connection.transaction() as db:
            cursor = db.execute(
                f'DELETE FROM "{table}" WHERE {where}',
                tuple(map_parameter(v) for v in key.values()),
            )
            if not cursor.rowcount:
                raise KeyError(key)
