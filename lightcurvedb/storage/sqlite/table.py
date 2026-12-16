"""Bind LightcurveDB models to SQLite columns and read them back."""

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel

from lightcurvedb.models.exceptions import StorageException
from lightcurvedb.storage.sqlite.connection import SQLiteConnection


class SQLiteTable:
    table: str
    schema: str
    model: type[BaseModel]
    not_found: type[StorageException]
    json_columns: tuple[str, ...] = ()

    def __init__(self, connection: SQLiteConnection):
        self.connection = connection

    async def setup(self) -> None:
        await self.connection.create_schema(self.schema)

    def parameters(self, model: BaseModel) -> dict:
        values = model.model_dump(mode="json")
        for name in self.json_columns:
            if values[name] is not None:
                values[name] = json.dumps(values[name])
        for name in values:
            value = getattr(model, name)
            if isinstance(value, datetime):
                if value.tzinfo is None:
                    value = value.replace(tzinfo=UTC)
                values[name] = value.astimezone(UTC).isoformat(timespec="microseconds")
        return values

    def insert(self, records: Sequence[BaseModel]) -> None:
        """Insert into the caller's transaction."""
        if not records:
            return
        columns = list(self.parameters(records[0]))
        markers = ", ".join(f":{name}" for name in columns)
        self.connection.executemany(
            f"INSERT INTO {self.table} ({', '.join(columns)}) VALUES ({markers})",
            (self.parameters(record) for record in records),
        )

    def update_row(self, record: BaseModel, key: str) -> None:
        values = self.parameters(record)
        fields = ", ".join(f"{name} = :{name}" for name in values if name != key)
        cursor = self.connection.execute(
            f"UPDATE {self.table} SET {fields} WHERE {key} = :{key}", values
        )
        if not cursor.rowcount:
            raise self.not_found(f"{self.table}: {values[key]} not found")

    async def select(
        self, clause: str = "", values: tuple = (), *, relation: str | None = None
    ) -> list[Any]:
        """Read rows as instances of the model registered by the concrete provider."""
        async with self.connection.transaction(write=False):
            rows = self.connection.execute(
                f"SELECT * FROM {relation or self.table} {clause}", values
            ).fetchall()
        result = []
        for row in rows:
            data = dict(row)
            for name in self.json_columns:
                if data[name] is not None:
                    data[name] = json.loads(data[name])
            result.append(self.model.model_validate(data))
        return result

    async def one(self, *, relation: str | None = None, **key: UUID | str | int) -> Any:
        predicate = " AND ".join(f"{name} = ?" for name in key)
        values = tuple(str(v) if isinstance(v, UUID) else v for v in key.values())
        rows = await self.select(f"WHERE {predicate}", values, relation=relation)
        if not rows:
            raise self.not_found(f"{self.table}: {key} not found")
        return rows[0]

    async def remove(self, **key: UUID | str | int) -> None:
        predicate = " AND ".join(f"{name} = ?" for name in key)
        values = tuple(str(v) if isinstance(v, UUID) else v for v in key.values())
        async with self.connection.transaction():
            cursor = self.connection.execute(
                f"DELETE FROM {self.table} WHERE {predicate}", values
            )
            if not cursor.rowcount:
                raise self.not_found(f"{self.table}: {key} not found")
