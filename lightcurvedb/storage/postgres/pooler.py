"""Shared connection and schema setup for PostgreSQL storage providers."""

from collections.abc import AsyncGenerator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Any, LiteralString

from opentelemetry import metrics, trace
from psycopg import AsyncConnection, AsyncCursor
from psycopg.rows import AsyncRowFactory
from psycopg_pool import AsyncConnectionPool


class PostgresPoolUser:
    def __init__(
        self,
        pool: AsyncConnectionPool,
        tracer: trace.Tracer | None = None,
        meter: metrics.Meter | None = None,
    ):
        self.pool = pool
        self.tracer = tracer or trace.get_tracer("lightcurvedb-postgres-pool-user")
        self.meter = meter or metrics.get_meter("lightcurvedb-postgres-pool-user")

    def connect(self) -> AbstractAsyncContextManager[AsyncConnection]:
        """Check out a connection for a storage operation."""
        return self.pool.connection()

    async def setup_schema(self, *statements: LiteralString) -> None:
        """Apply schema statements together, serializing concurrent initializers."""
        async with self.connect() as conn, conn.transaction():
            await conn.execute(
                "SELECT pg_advisory_xact_lock(hashtext('lightcurvedb.catalog'))"
            )

            for statement in statements:
                await conn.execute(statement)

    @asynccontextmanager
    async def cursor(
        self, *, row_factory: AsyncRowFactory[Any] | None = None
    ) -> AsyncGenerator[AsyncCursor[Any], None]:
        """Open a driver cursor with the requested or connection-default row factory."""
        async with (
            self.connect() as conn,
            conn.cursor(row_factory=row_factory or conn.row_factory) as cur,
        ):
            yield cur
