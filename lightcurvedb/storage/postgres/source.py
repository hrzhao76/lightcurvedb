"""
PostgreSQL implementation of SourceStorage protocol.
"""

from collections.abc import Sequence
from typing import Any, LiteralString, cast
from uuid import UUID

from psycopg.rows import class_row, dict_row
from psycopg.types.json import Jsonb

from lightcurvedb.models.exceptions import CatalogNotFound, SourceNotFoundException
from lightcurvedb.models.source import Source
from lightcurvedb.models.source_catalog import (
    AstroqueryService,
    EphemerisPoint,
    EphemerisRecord,
    SolarSystemObject,
)
from lightcurvedb.storage.postgres.catalog_schema import SOURCE_CATALOG
from lightcurvedb.storage.postgres.pooler import PostgresPoolUser
from lightcurvedb.storage.prototype.source import ProvidesSourceStorage
from lightcurvedb.storage.source_queries import (
    FIXED_SOURCE_FILTER,
    SourceQueries,
    ephemeris_record,
    patched_record,
    updated_ephemeris,
)

INSERT_SOURCE = """
    INSERT INTO sources (
        source_id, socat_id, name, ra, dec, variable, extra,
        flux_mjy, monitored, pointing, properties
    ) VALUES (
        %(source_id)s, %(socat_id)s, %(name)s, %(ra)s, %(dec)s, %(variable)s,
        %(extra)s, %(flux_mjy)s, %(monitored)s, %(pointing)s, %(properties)s
    )
"""

UPDATE_SOURCE = """
    UPDATE sources SET socat_id = %(socat_id)s, name = %(name)s,
        ra = %(ra)s, dec = %(dec)s, variable = %(variable)s, extra = %(extra)s,
        flux_mjy = %(flux_mjy)s, monitored = %(monitored)s,
        pointing = %(pointing)s, properties = %(properties)s
    WHERE source_id = %(source_id)s AND NOT is_unassigned
"""


def source_parameters(source: Source) -> dict[str, Any]:
    """Prepare a source row for a parameterized insert or update."""
    params = source.model_dump()

    for key in ("extra", "properties"):
        metadata = getattr(source, key)
        params[key] = (
            metadata.model_dump_json(exclude_unset=True)
            if metadata is not None
            else None
        )

    return params


class PostgresSourceStorage(SourceQueries, ProvidesSourceStorage, PostgresPoolUser):
    """
    PostgreSQL source storage.
    """

    marker = "%s"

    async def read_source_rows(
        self, statement: str, parameters: Sequence[object]
    ) -> list[dict[str, Any]]:
        """Run a catalog selection with bound parameters on the pool."""
        async with self.cursor(row_factory=dict_row) as cur:
            await cur.execute(cast(LiteralString, statement), parameters)
            return await cur.fetchall()

    async def setup(self) -> None:
        """Create the source, solar system object, ephemeris and service tables."""
        await self.setup_schema(SOURCE_CATALOG)

    async def create(self, source: Source) -> UUID:
        """Insert a source and return its native ID."""
        with self.tracer.start_as_current_span("create_source") as span:
            span.set_attribute("source.source_id", str(source.source_id))

            row = source_parameters(source)

            async with self.cursor() as cur:
                await cur.execute(INSERT_SOURCE, row)

            return UUID(str(row["source_id"]))

    async def create_batch(self, sources: list[Source]) -> list[UUID]:
        """Insert sources and return their native IDs in input order."""
        with self.tracer.start_as_current_span("create_batch_sources") as span:
            span.set_attribute("source.num_sources", len(sources))

            if not sources:
                return []

            rows = [source_parameters(source) for source in sources]

            async with self.cursor() as cur, cur.connection.transaction():
                await cur.executemany(INSERT_SOURCE, rows)

            return [UUID(str(row["source_id"])) for row in rows]

    async def get(self, source_id: UUID) -> Source:
        """
        Get source by ID.
        """

        query = """
            SELECT *
            FROM sources
            WHERE source_id = %(source_id)s AND NOT is_unassigned
        """

        with self.tracer.start_as_current_span("get_source") as span:
            span.set_attribute("source.source_id", str(source_id))

            async with self.cursor(row_factory=class_row(Source)) as cur:
                await cur.execute(query, {"source_id": source_id})
                row = await cur.fetchone()

                if not row:
                    raise SourceNotFoundException(f"Source {source_id} not found")

                return row

    async def get_by_socat_id(self, socat_id: UUID) -> Source:
        """Find a source by native ID or SOCat alias, preferring the native ID."""
        query = """
            SELECT *
            FROM sources
            WHERE (socat_id = %(socat_id)s OR source_id = %(socat_id)s)
              AND NOT is_unassigned
            ORDER BY (source_id = %(socat_id)s) DESC
            LIMIT 1
        """

        with self.tracer.start_as_current_span("get_source_by_socat_id") as span:
            span.set_attribute("source.socat_id", str(socat_id))

            async with self.cursor(row_factory=class_row(Source)) as cur:
                await cur.execute(query, {"socat_id": socat_id})
                row = await cur.fetchone()

                if not row:
                    raise SourceNotFoundException(
                        f"Source with SOcat ID {socat_id} not found"
                    )

                return row

    async def get_all(self) -> list[Source]:
        """Get all sources."""
        query = """
            SELECT *
            FROM sources
            WHERE NOT is_unassigned
            ORDER BY source_id
        """

        with self.tracer.start_as_current_span("get_all_sources"):
            async with self.cursor(row_factory=class_row(Source)) as cur:
                await cur.execute(query)
                return await cur.fetchall()

    async def update(self, source: Source) -> None:
        """Replace the fields of an existing source."""
        async with self.cursor() as cur:
            await cur.execute(UPDATE_SOURCE, source_parameters(source))
            if cur.rowcount == 0:
                raise SourceNotFoundException(f"Source {source.source_id} not found")

    async def delete(self, source_id: UUID) -> None:
        """
        Delete a source by ID.
        """

        with self.tracer.start_as_current_span("delete_source") as span:
            span.set_attribute("source.source_id", str(source_id))

            if not await self.delete_catalog_source(source_id):
                raise SourceNotFoundException(f"Source {source_id} not found")

    async def delete_catalog_source(
        self, source_id: UUID, *, fixed_only: bool = False
    ) -> bool:
        """Remove the catalog entry while preserving an existing candidate review."""
        selection = FIXED_SOURCE_FILTER if fixed_only else "NOT is_unassigned"
        async with self.cursor() as cur, cur.connection.transaction():
            await cur.execute(
                f"SELECT status FROM sources WHERE source_id = %s AND {selection} FOR UPDATE",
                (source_id,),
            )
            row = await cur.fetchone()
            if row is None:
                return False
            if row[0] is None:
                await cur.execute(
                    "DELETE FROM sources WHERE source_id = %s", (source_id,)
                )
            else:
                await cur.execute(
                    """UPDATE sources SET is_unassigned = TRUE, name = NULL, socat_id = NULL,
                           flux_mjy = NULL, monitored = FALSE, pointing = FALSE, variable = FALSE,
                           extra = NULL, properties = NULL
                       WHERE source_id = %s""",
                    (source_id,),
                )
            return True

    async def get_in_bounds(
        self, ra_min: float, ra_max: float, dec_min: float, dec_max: float
    ) -> list[Source]:
        """
        Get all sources within rectangular RA/Dec bounds.
        """

        query = """
            SELECT *
            FROM sources
            WHERE (ra BETWEEN %(ra_min)s AND %(ra_max)s
                   OR (%(ra_min)s > %(ra_max)s AND
                       (ra >= %(ra_min)s OR ra <= %(ra_max)s)))
              AND dec BETWEEN %(dec_min)s AND %(dec_max)s
              AND NOT is_unassigned
        """

        with self.tracer.start_as_current_span("get_sources_in_bounds") as span:
            span.set_attribute("source.ra_min", ra_min)
            span.set_attribute("source.ra_max", ra_max)
            span.set_attribute("source.dec_min", dec_min)
            span.set_attribute("source.dec_max", dec_max)

            params = {
                "ra_min": ra_min,
                "ra_max": ra_max,
                "dec_min": dec_min,
                "dec_max": dec_max,
            }

            async with self.cursor(row_factory=class_row(Source)) as cur:
                await cur.execute(query, params)
                return await cur.fetchall()

    async def update_fixed(self, source_id: UUID, changes: dict[str, Any]) -> Source:
        """Patch an existing fixed source, requiring both sky coordinates."""
        async with (
            self.cursor(row_factory=class_row(Source)) as cur,
            cur.connection.transaction(),
        ):
            await cur.execute(
                f"SELECT * FROM sources WHERE source_id = %s AND {FIXED_SOURCE_FILTER} FOR UPDATE",
                (source_id,),
            )
            current = await cur.fetchone()
            if current is None:
                raise CatalogNotFound(f"No fixed source with ID {source_id}")

            source = patched_record(current, changes, "source_id")
            await cur.execute(UPDATE_SOURCE, source_parameters(source))

            return source

    async def delete_fixed(self, source_id: UUID, missing_ok: bool = False) -> None:
        """Delete a fixed source, optionally ignoring a missing record."""
        removed = await self.delete_catalog_source(source_id, fixed_only=True)
        if not removed and not missing_ok:
            raise CatalogNotFound(f"No fixed source with ID {source_id}")

    async def create_sso(self, obj: SolarSystemObject) -> SolarSystemObject:
        """Register a solar system object under its native ID."""
        async with self.cursor() as cur:
            await cur.execute(
                "INSERT INTO solarsystem_objects (sso_id, name, mpc_id, monitored, pointing) "
                "VALUES (%(sso_id)s, %(name)s, %(mpc_id)s, %(monitored)s, %(pointing)s)",
                obj.model_dump(),
            )

        return obj

    async def update_sso(
        self, sso_id: UUID, changes: dict[str, Any]
    ) -> SolarSystemObject:
        """Patch a solar system object's name, MPC number or observing flags."""
        async with (
            self.cursor(row_factory=class_row(SolarSystemObject)) as cur,
            cur.connection.transaction(),
        ):
            await cur.execute(
                "SELECT * FROM solarsystem_objects WHERE sso_id = %s FOR UPDATE",
                (sso_id,),
            )
            obj = await cur.fetchone()
            if obj is None:
                raise CatalogNotFound(f"No solar system object with ID {sso_id}")

            obj = patched_record(obj, changes, "sso_id")
            await cur.execute(
                "UPDATE solarsystem_objects SET name=%(name)s, mpc_id=%(mpc_id)s, "
                "monitored=%(monitored)s, pointing=%(pointing)s WHERE sso_id=%(sso_id)s",
                obj.model_dump(),
            )

            return obj

    async def delete_sso(self, sso_id: UUID, missing_ok: bool = False) -> None:
        """Remove the object and its ephemeris, clearing linked target coordinates."""
        async with self.cursor() as cur, cur.connection.transaction():
            await cur.execute(
                "DELETE FROM solarsystem_objects WHERE sso_id = %s", (sso_id,)
            )

            if cur.rowcount:
                await cur.execute(
                    """UPDATE sources SET ra=NULL, dec=NULL
                       WHERE (source_id=%s OR socat_id=%s) AND status IS NULL""",
                    (sso_id, sso_id),
                )
            elif not missing_ok:
                raise CatalogNotFound(f"No solar system object with ID {sso_id}")

    async def save_ephemeris(
        self,
        fields: dict[str, Any],
        *,
        existing_id: UUID | None = None,
        name: str | None = None,
        mpc_id: int | None = None,
    ) -> EphemerisRecord:
        """Create or patch a UTC ephemeris point and check its parent's identifiers."""
        async with (
            self.cursor(row_factory=dict_row) as cur,
            cur.connection.transaction(),
        ):
            if existing_id is None:
                point = EphemerisPoint.model_validate(fields)
            else:
                await cur.execute(
                    "SELECT * FROM moving_sources WHERE ephem_id = %s FOR UPDATE",
                    (existing_id,),
                )
                current = await cur.fetchone()
                if current is None:
                    raise CatalogNotFound(f"No ephemeris with ID {existing_id}")

                point = updated_ephemeris(current, fields)

            await cur.execute(
                "SELECT * FROM solarsystem_objects WHERE sso_id = %s FOR SHARE",
                (point.sso_id,),
            )
            parent = await cur.fetchone()
            if parent is None:
                raise CatalogNotFound(f"No solar system object with ID {point.sso_id}")

            record = ephemeris_record(point, SolarSystemObject(**parent), name, mpc_id)

            if existing_id is None:
                sql = (
                    "INSERT INTO moving_sources (ephem_id, sso_id, time, ra_deg, dec_deg, flux_mjy) "
                    "VALUES (%(ephem_id)s, %(sso_id)s, %(time)s, %(ra_deg)s, %(dec_deg)s, %(flux_mjy)s)"
                )
            else:
                sql = (
                    "UPDATE moving_sources SET sso_id=%(sso_id)s, time=%(time)s, ra_deg=%(ra_deg)s, "
                    "dec_deg=%(dec_deg)s, flux_mjy=%(flux_mjy)s WHERE ephem_id=%(ephem_id)s"
                )

            await cur.execute(sql, point.model_dump())

            return record

    async def delete_ephemeris(self, ephem_id: UUID, missing_ok: bool = False) -> None:
        """Delete one ephemeris point, optionally ignoring a missing record."""
        async with self.cursor() as cur:
            await cur.execute(
                "DELETE FROM moving_sources WHERE ephem_id=%s", (ephem_id,)
            )
            if not cur.rowcount and not missing_ok:
                raise CatalogNotFound(f"No ephemeris with ID {ephem_id}")

    async def create_service(self, service: AstroqueryService) -> AstroqueryService:
        """Register an Astroquery service and its JSON configuration."""
        async with self.cursor() as cur:
            await cur.execute(
                "INSERT INTO astroquery_services (service_id, name, config) VALUES (%s, %s, %s)",
                (service.service_id, service.name, Jsonb(service.config)),
            )

        return service

    async def update_service(
        self, service_id: UUID, changes: dict[str, Any]
    ) -> AstroqueryService:
        """Patch a service's name or JSON configuration."""
        async with (
            self.cursor(row_factory=class_row(AstroqueryService)) as cur,
            cur.connection.transaction(),
        ):
            await cur.execute(
                "SELECT * FROM astroquery_services WHERE service_id=%s FOR UPDATE",
                (service_id,),
            )
            current = await cur.fetchone()
            if current is None:
                raise CatalogNotFound(f"No service with ID {service_id}")

            service = patched_record(current, changes, "service_id")
            await cur.execute(
                "UPDATE astroquery_services SET name=%s, config=%s WHERE service_id=%s",
                (service.name, Jsonb(service.config), service_id),
            )

            return service

    async def delete_service(self, service_id: UUID, missing_ok: bool = False) -> None:
        """Delete an Astroquery service, optionally ignoring a missing record."""
        async with self.cursor() as cur:
            await cur.execute(
                "DELETE FROM astroquery_services WHERE service_id=%s", (service_id,)
            )
            if not cur.rowcount and not missing_ok:
                raise CatalogNotFound(f"No service with ID {service_id}")
