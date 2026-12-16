"""Coordinate SQLite transactions across providers on one asynchronous backend."""

import asyncio
import sqlite3
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from os import PathLike
from typing import Self


class SQLiteConnection(sqlite3.Connection):
    def __init__(self, database: str | PathLike[str]) -> None:
        super().__init__(database, timeout=0)
        self.lock = asyncio.Lock()
        self.owner: asyncio.Task | None = None

    async def execute_when_available(self, statement: str) -> None:
        """Yield while waiting for a file lock, up to sqlite3's default five seconds."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 5

        while True:
            try:
                self.execute(statement).close()
                return
            except sqlite3.OperationalError as error:
                if error.sqlite_errorcode & 0xFF != sqlite3.SQLITE_BUSY:
                    raise

                remaining = deadline - loop.time()
                if remaining <= 0:
                    raise
                await asyncio.sleep(min(0.01, remaining))

    @asynccontextmanager
    async def transaction(self, *, write: bool = True) -> AsyncGenerator[Self, None]:
        """Queue other tasks and keep nested writes atomic within the owning task."""
        task = asyncio.current_task()
        if self.owner is task:
            if not write:
                yield self
                return

            self.execute("SAVEPOINT nested_write")
            try:
                yield self
            except BaseException:
                self.execute("ROLLBACK TO nested_write")
                raise
            finally:
                self.execute("RELEASE nested_write")
            return

        async with self.lock:
            await self.execute_when_available("BEGIN IMMEDIATE" if write else "BEGIN")
            self.owner = task

            try:
                if not write:
                    # BEGIN defers taking the shared lock until the first database read.
                    await self.execute_when_available("PRAGMA schema_version")

                yield self
                await self.execute_when_available("COMMIT")
            except BaseException:
                self.rollback()
                raise
            finally:
                self.owner = None

    async def create_schema(self, schema: str) -> None:
        """Run the table and index definitions without executescript's implicit commit."""
        async with self.transaction():
            start = 0
            for end, character in enumerate(schema, start=1):
                if character == ";" and sqlite3.complete_statement(schema[start:end]):
                    self.execute(schema[start:end])
                    start = end

            if schema[start:].strip():
                self.execute(schema[start:])
