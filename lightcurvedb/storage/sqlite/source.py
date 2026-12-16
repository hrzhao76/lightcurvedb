"""Canonical sources and observing instruments."""

import json
from collections.abc import Sequence
from typing import Any
from uuid import UUID

from pydantic import BaseModel

from lightcurvedb.models import Instrument, Source
from lightcurvedb.models.exceptions import (
    CatalogNotFound,
    InstrumentNotFoundException,
    SourceNotFoundException,
)
from lightcurvedb.models.source_catalog import (
    AstroqueryService,
    EphemerisPoint,
    EphemerisRecord,
    SolarSystemObject,
)
from lightcurvedb.storage.source_queries import (
    SourceQueries,
    ephemeris_record,
    patched_record,
    updated_ephemeris,
    utc_timestamp,
)
from lightcurvedb.storage.sqlite.catalog_schema import SOURCE_CATALOG
from lightcurvedb.storage.sqlite.table import SQLiteTable


class SQLiteSourceStorage(SourceQueries, SQLiteTable):
    """Store source identities, solar system ephemerides and catalog services."""

    table = "sources"
    model = Source
    not_found = SourceNotFoundException
    json_columns = ("extra", "properties")
    schema = SOURCE_CATALOG

    def parameters(self, model: BaseModel) -> dict[str, Any]:
        """Bind source columns and encode only the supplied nested metadata fields."""
        values = model.model_dump(mode="json", exclude=set(self.json_columns))

        for name in self.json_columns:
            field = getattr(model, name)
            values[name] = (
                field.model_dump_json(exclude_unset=True) if field is not None else None
            )

        return values

    async def read_source_rows(
        self, statement: str, parameters: Sequence[object]
    ) -> list[dict[str, Any]]:
        """Execute a parameterized source catalog query on the shared connection."""
        async with self.connection.transaction(write=False) as db:
            return [dict(row) for row in db.execute(statement, parameters)]

    async def create(self, source: Source) -> UUID:
        async with self.connection.transaction():
            self.insert([source])

        return source.source_id

    async def create_batch(self, sources: list[Source]) -> list[UUID]:
        async with self.connection.transaction():
            self.insert(sources)

        return [source.source_id for source in sources]

    async def update(self, source: Source) -> None:
        async with self.connection.transaction():
            await self.get(source.source_id)
            self.update_row(source, "source_id")

    async def get(self, source_id: UUID) -> Source:
        return await self.one(source_id=source_id, is_unassigned=False)

    async def get_by_socat_id(self, socat_id: UUID) -> Source:
        """Look up a native identifier first, followed by its SOCat alias."""
        rows = await self.select(
            "WHERE NOT is_unassigned AND (socat_id = ? OR source_id = ?) "
            "ORDER BY (source_id = ?) DESC LIMIT 1",
            (str(socat_id),) * 3,
        )
        if not rows:
            raise SourceNotFoundException(f"Source with SOCat ID {socat_id} not found")

        return rows[0]

    async def get_all(self) -> list[Source]:
        return await self.select("WHERE NOT is_unassigned ORDER BY source_id")

    async def get_in_bounds(
        self, ra_min: float, ra_max: float, dec_min: float, dec_max: float
    ) -> list[Source]:
        """Select sources in inclusive signed RA and declination bounds, in degrees."""
        ra_operator = "OR" if ra_min > ra_max else "AND"
        return await self.select(
            f"WHERE NOT is_unassigned AND (ra >= ? {ra_operator} ra <= ?) AND dec BETWEEN ? AND ? "
            "ORDER BY source_id",
            (ra_min, ra_max, dec_min, dec_max),
        )

    async def delete(self, source_id: UUID) -> None:
        async with self.connection.transaction() as db:
            row = db.execute(
                "SELECT status FROM sources WHERE source_id = ? AND NOT is_unassigned",
                (str(source_id),),
            ).fetchone()
            if row is None:
                raise SourceNotFoundException(f"Source {source_id} not found")

            if row["status"] is None:
                db.execute("DELETE FROM sources WHERE source_id = ?", (str(source_id),))
            else:
                db.execute(
                    """UPDATE sources SET is_unassigned = TRUE, socat_id = NULL, name = NULL,
                       flux_mjy = NULL, monitored = FALSE, pointing = FALSE, variable = FALSE,
                       extra = NULL, properties = NULL WHERE source_id = ?""",
                    (str(source_id),),
                )

    async def update_fixed(self, source_id: UUID, changes: dict[str, Any]) -> Source:
        """Patch a fixed source by its native ID."""
        async with self.connection.transaction():
            sources = await self.fixed_sources(source_id=source_id)
            if not sources:
                raise CatalogNotFound(f"No fixed source with ID {source_id}")

            source = patched_record(sources[0], changes, "source_id")
            self.update_row(source, "source_id")

            return source

    async def delete_fixed(self, source_id: UUID, missing_ok: bool = False) -> None:
        """Delete a fixed source by its native ID."""
        async with self.connection.transaction():
            if await self.fixed_sources(source_id=source_id):
                await self.delete(source_id)
            elif not missing_ok:
                raise CatalogNotFound(f"No fixed source with ID {source_id}")

    async def create_sso(self, obj: SolarSystemObject) -> SolarSystemObject:
        """Register a solar system object as the parent of its ephemeris points."""
        async with self.connection.transaction() as db:
            db.execute(
                "INSERT INTO solarsystem_objects (sso_id, name, mpc_id, monitored, pointing) "
                "VALUES (:sso_id, :name, :mpc_id, :monitored, :pointing)",
                obj.model_dump(mode="json"),
            )

        return obj

    async def update_sso(
        self, sso_id: UUID, changes: dict[str, Any]
    ) -> SolarSystemObject:
        """Patch the time-independent fields of a solar system object."""
        async with self.connection.transaction() as db:
            objects = await self.find_ssos(sso_id=sso_id)
            if not objects:
                raise CatalogNotFound(f"No solar system object with ID {sso_id}")

            obj = patched_record(objects[0], changes, "sso_id")
            db.execute(
                "UPDATE solarsystem_objects SET name=:name, mpc_id=:mpc_id, "
                "monitored=:monitored, pointing=:pointing WHERE sso_id=:sso_id",
                obj.model_dump(mode="json"),
            )

            return obj

    async def delete_sso(self, sso_id: UUID, missing_ok: bool = False) -> None:
        """Delete the object and its ephemeris, preserving candidate positions."""
        async with self.connection.transaction() as db:
            cur = db.execute(
                "DELETE FROM solarsystem_objects WHERE sso_id=?", (str(sso_id),)
            )

            if cur.rowcount:
                db.execute(
                    "UPDATE sources SET ra=NULL, dec=NULL WHERE status IS NULL "
                    "AND (source_id=:id OR socat_id=:id)",
                    {"id": str(sso_id)},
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
        """Insert or patch an ephemeris point in UTC and check its parent identifiers."""
        async with self.connection.transaction() as db:
            if existing_id is None:
                point = EphemerisPoint.model_validate(fields)
            else:
                current = db.execute(
                    "SELECT * FROM moving_sources WHERE ephem_id=?", (str(existing_id),)
                ).fetchone()
                if current is None:
                    raise CatalogNotFound(f"No ephemeris with ID {existing_id}")

                point = updated_ephemeris(current, fields)

            parents = await self.find_ssos(sso_id=point.sso_id)
            if not parents:
                raise CatalogNotFound(f"No solar system object with ID {point.sso_id}")

            record = ephemeris_record(point, parents[0], name, mpc_id)

            if existing_id is None:
                sql = (
                    "INSERT INTO moving_sources (ephem_id, sso_id, time, ra_deg, dec_deg, flux_mjy) "
                    "VALUES (:ephem_id, :sso_id, :time, :ra_deg, :dec_deg, :flux_mjy)"
                )
            else:
                sql = (
                    "UPDATE moving_sources SET sso_id=:sso_id, time=:time, ra_deg=:ra_deg, "
                    "dec_deg=:dec_deg, flux_mjy=:flux_mjy WHERE ephem_id=:ephem_id"
                )

            db.execute(
                sql, point.model_dump(mode="json") | {"time": utc_timestamp(point.time)}
            )

            return record

    async def delete_ephemeris(self, ephem_id: UUID, missing_ok: bool = False) -> None:
        """Delete one ephemeris point by ID."""
        async with self.connection.transaction() as db:
            cur = db.execute(
                "DELETE FROM moving_sources WHERE ephem_id=?", (str(ephem_id),)
            )
            if not cur.rowcount and not missing_ok:
                raise CatalogNotFound(f"No ephemeris with ID {ephem_id}")

    async def create_service(self, service: AstroqueryService) -> AstroqueryService:
        """Store a catalog lookup service and its JSON configuration."""
        async with self.connection.transaction() as db:
            db.execute(
                "INSERT INTO astroquery_services (service_id, name, config) VALUES (?, ?, ?)",
                (
                    str(service.service_id),
                    service.name,
                    json.dumps(service.config, allow_nan=False),
                ),
            )

        return service

    async def update_service(
        self, service_id: UUID, changes: dict[str, Any]
    ) -> AstroqueryService:
        """Patch the name or configuration of a catalog lookup service."""
        async with self.connection.transaction() as db:
            records = await self.find_services(service_id=service_id)
            if not records:
                raise CatalogNotFound(f"No service with ID {service_id}")

            service = patched_record(records[0], changes, "service_id")
            db.execute(
                "UPDATE astroquery_services SET name=?, config=? WHERE service_id=?",
                (
                    service.name,
                    json.dumps(service.config, allow_nan=False),
                    str(service_id),
                ),
            )

            return service

    async def delete_service(self, service_id: UUID, missing_ok: bool = False) -> None:
        """Delete a catalog lookup service by ID."""
        async with self.connection.transaction() as db:
            cur = db.execute(
                "DELETE FROM astroquery_services WHERE service_id=?", (str(service_id),)
            )
            if not cur.rowcount and not missing_ok:
                raise CatalogNotFound(f"No service with ID {service_id}")


class SQLiteInstrumentStorage(SQLiteTable):
    table = "instruments"
    model = Instrument
    not_found = InstrumentNotFoundException
    json_columns = ("details",)
    schema = """
        CREATE TABLE IF NOT EXISTS instruments (
            frequency INTEGER NOT NULL, module TEXT NOT NULL, telescope TEXT NOT NULL,
            instrument TEXT NOT NULL, details TEXT NOT NULL, PRIMARY KEY (frequency, module)
        );
    """

    async def create(self, instrument: Instrument) -> str:
        async with self.connection.transaction():
            self.insert([instrument])

        return instrument.instrument

    async def create_batch(self, instruments: list[Instrument]) -> list[str]:
        async with self.connection.transaction():
            self.insert(instruments)

        return [instrument.instrument for instrument in instruments]

    async def get(self, frequency: int, module: str) -> Instrument:
        return await self.one(frequency=frequency, module=module)

    async def get_all(self) -> list[Instrument]:
        return await self.select("ORDER BY frequency, module")

    async def delete(self, frequency: int, module: str) -> None:
        await self.remove(frequency=frequency, module=module)
