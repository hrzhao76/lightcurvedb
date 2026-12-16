"""Map records and discovery queries on the backend's PostgreSQL pool."""

from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from typing import Any, LiteralString, cast
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.sql import SQL, Composed, Identifier, Placeholder
from psycopg.types.json import Jsonb

from lightcurvedb.models.mapcat import MAP_TABLES, MapRecord
from lightcurvedb.storage.map_queries import MapQueries, map_values
from lightcurvedb.storage.postgres.catalog_schema import MAP_CATALOG
from lightcurvedb.storage.postgres.pooler import PostgresPoolUser


def map_parameter(value: object) -> object:
    """Encode structure as JSONB and interpret naive timestamps as UTC."""
    if isinstance(value, datetime) and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    if isinstance(value, (dict, list)):
        return Jsonb(value)

    return value


def column_bindings(columns: Iterable[str], separator: SQL) -> Composed:
    """Bind each column to a parameter for an assignment or a key lookup."""
    return separator.join(SQL("{} = %s").format(Identifier(name)) for name in columns)


class PostgresMapStorage(PostgresPoolUser, MapQueries):
    """Store map records and their observation links on the backend's pool."""

    marker = "%s"

    async def setup(self) -> None:
        """Create the map catalog tables and their indexes."""
        await self.setup_schema(MAP_CATALOG)

    async def read_rows(
        self, statement: str, parameters: Sequence[object]
    ) -> list[dict[str, Any]]:
        """Run a map selection with the parameters in their PostgreSQL types."""
        async with self.cursor(row_factory=dict_row) as cur:
            # MapQueries builds statements from registered record types and validated fields.
            await cur.execute(
                cast(LiteralString, statement),
                tuple(map_parameter(v) for v in parameters),
            )
            return await cur.fetchall()

    async def create(self, record: MapRecord) -> MapRecord:
        """Insert a map record, advancing its ID sequence after an explicit import."""
        table, key = MAP_TABLES[type(record)]
        values = {
            name: map_parameter(value) for name, value in map_values(record).items()
        }
        if len(key) == 1 and values[key[0]] is None:
            del values[key[0]]

        columns = SQL(", ").join(Identifier(name) for name in values)
        markers = SQL(", ").join(Placeholder() for _ in values)
        imported_serial = len(key) == 1 and isinstance(values.get(key[0]), int)

        async with (
            self.cursor(row_factory=dict_row) as cur,
            cur.connection.transaction(),
        ):
            if imported_serial:
                # Keep a concurrent insert from allocating the imported serial ID.
                await cur.execute(
                    SQL("LOCK TABLE {} IN SHARE ROW EXCLUSIVE MODE").format(
                        Identifier(table)
                    )
                )

            await cur.execute(
                SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING *").format(
                    Identifier(table), columns, markers
                ),
                tuple(values.values()),
            )
            row = await cur.fetchone()
            if row is None:
                raise ValueError(f"Inserting into {table} returned no record")

            if imported_serial:
                identifier = values[key[0]]
                await cur.execute(
                    "SELECT setval(seq, %s) "
                    "FROM (SELECT pg_get_serial_sequence(%s, %s)::regclass AS seq) s "
                    "WHERE %s > COALESCE(pg_sequence_last_value(seq), 0)",
                    (identifier, table, key[0], identifier),
                )

            return self.record(type(record), row)

    async def update(self, record: MapRecord) -> MapRecord:
        """Replace the record identified by its primary key."""
        table, key = MAP_TABLES[type(record)]
        values = {
            name: map_parameter(value) for name, value in map_values(record).items()
        }

        changes = [name for name in values if name not in key]
        if not changes:
            return await self.get(type(record), **dict(record))

        async with (
            self.cursor(row_factory=dict_row) as cur,
            cur.connection.transaction(),
        ):
            await cur.execute(
                SQL("UPDATE {} SET {} WHERE {} RETURNING *").format(
                    Identifier(table),
                    column_bindings(changes, SQL(", ")),
                    column_bindings(key, SQL(" AND ")),
                ),
                tuple(values[k] for k in (*changes, *key)),
            )
            row = await cur.fetchone()
            if row is None:
                raise KeyError(tuple(values[k] for k in key))

            return self.record(type(record), row)

    async def delete(self, model: type[MapRecord], **key: UUID | str | int) -> None:
        """Delete a record by its complete primary key and cascade its references."""
        table, primary_key = MAP_TABLES[model]
        if key.keys() != set(primary_key):
            raise ValueError(f"Supply the primary key {primary_key}")

        async with self.cursor() as cur:
            await cur.execute(
                SQL("DELETE FROM {} WHERE {}").format(
                    Identifier(table), column_bindings(key, SQL(" AND "))
                ),
                tuple(key.values()),
            )
            if not cur.rowcount:
                raise KeyError(key)
