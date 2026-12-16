"""SQLite storage for flux observations and cutouts."""

import json
import sqlite3
from io import BytesIO
from uuid import UUID

import pyarrow.parquet as pq
from pydantic import TypeAdapter
from uuid_extensions import uuid7

from lightcurvedb.models import Cutout, FluxMeasurement, UnassignedFluxMeasurement
from lightcurvedb.models.exceptions import (
    CutoutNotFoundException,
    FluxMeasurementNotFoundException,
    UnassignedFluxMeasurementNotFoundException,
)
from lightcurvedb.models.flags import (
    CATALOG_ASSIGNMENTS,
    REVIEW_ASSIGNMENTS,
    PhotometryAssignment,
)
from lightcurvedb.storage.sqlite.table import SQLiteTable

CATALOG_OBSERVATIONS = f"assignment IN {tuple(map(int, CATALOG_ASSIGNMENTS))}"
REVIEW_OBSERVATIONS = f"assignment IN {tuple(map(int, REVIEW_ASSIGNMENTS))}"


class SQLiteObservationStorage(SQLiteTable):
    """Read observations under their catalog or review identity."""

    def observation_rows(self, *, unassigned: bool) -> str:
        state = REVIEW_OBSERVATIONS if unassigned else CATALOG_OBSERVATIONS
        return f"(SELECT * FROM {self.table} WHERE {state})"


class SQLiteFluxStorage(SQLiteObservationStorage):
    table = "flux_measurements"
    model = FluxMeasurement
    not_found = FluxMeasurementNotFoundException
    json_columns = ("extra",)
    schema = """
        CREATE TABLE IF NOT EXISTS flux_measurements (
            measurement_id TEXT PRIMARY KEY NOT NULL,
            frequency INTEGER NOT NULL, module TEXT NOT NULL,
            source_id TEXT NOT NULL REFERENCES sources(source_id),
            assignment INTEGER NOT NULL DEFAULT 0,
            time TEXT NOT NULL,
            ra REAL NOT NULL CHECK (ra BETWEEN -180 AND 180),
            dec REAL NOT NULL CHECK (dec BETWEEN -90 AND 90),
            ra_uncertainty REAL, dec_uncertainty REAL,
            flux REAL NOT NULL, flux_err REAL NOT NULL, extra TEXT,
            flags INTEGER NOT NULL DEFAULT 0,
            flag_overrides INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (frequency, module) REFERENCES instruments(frequency, module)
        );
        CREATE INDEX IF NOT EXISTS idx_flux_source_time ON flux_measurements(source_id, time);
    """

    async def create(self, measurement: FluxMeasurement) -> UUID:
        async with self.connection.transaction():
            self.insert([measurement])
        return measurement.measurement_id

    async def create_batch(
        self, measurements: list[FluxMeasurement], bulk_insert_mode=None
    ) -> None:
        async with self.connection.transaction():
            self.insert(measurements)

    async def ingest_dataframe(self, parquet_bytes: BytesIO, parquet_ingest_mode=None):
        table = pq.read_table(parquet_bytes)
        unknown = set(table.column_names).difference(self.model.model_fields)
        if unknown:
            raise ValueError(f"Unknown flux columns: {', '.join(sorted(unknown))}")
        measurements = []
        for row in table.to_pylist():
            if row.get("measurement_id") is None:
                row["measurement_id"] = uuid7()
            if isinstance(row.get("extra"), str):
                row["extra"] = json.loads(row["extra"])
            measurements.append(self.model.model_validate(row))
        await self.create_batch(measurements)

    async def get(self, measurement_id: UUID) -> FluxMeasurement:
        return await self.one(
            measurement_id=measurement_id,
            relation=self.observation_rows(unassigned=False),
        )

    async def get_all_for_source(self, source_id: UUID) -> list[FluxMeasurement]:
        return await self.select(
            "WHERE source_id = ? ORDER BY time",
            (str(source_id),),
            relation=self.observation_rows(unassigned=False),
        )

    async def observed_source_ids(self) -> list[UUID]:
        async with self.connection.transaction(write=False) as db:
            rows = db.execute(
                f"SELECT DISTINCT source_id FROM flux_measurements WHERE {CATALOG_OBSERVATIONS}"
            )
            return TypeAdapter(list[UUID]).validate_python(row[0] for row in rows)

    async def delete(self, measurement_id: UUID) -> None:
        """Remove catalog photometry, retaining the original candidate detection."""
        async with self.connection.transaction() as db:
            measurement = await self.get(measurement_id)
            if measurement.assignment != PhotometryAssignment.ASSIGNED:
                await self.remove(measurement_id=measurement_id)
                return
            cutout = db.execute(
                f"SELECT 1 FROM cutouts WHERE measurement_id = ? AND {CATALOG_OBSERVATIONS}",
                (str(measurement_id),),
            ).fetchone()
            if cutout is not None:
                raise sqlite3.IntegrityError(
                    f"Cutout still references measurement {measurement_id}"
                )

            db.execute(
                "UPDATE flux_measurements SET assignment = ? WHERE measurement_id = ?",
                (PhotometryAssignment.UNASSIGNED, str(measurement_id)),
            )


class SQLiteUnassignedFluxStorage(SQLiteFluxStorage):
    model = UnassignedFluxMeasurement
    not_found = UnassignedFluxMeasurementNotFoundException

    async def get(self, measurement_id: UUID) -> UnassignedFluxMeasurement:
        return await self.one(
            measurement_id=measurement_id,
            relation=self.observation_rows(unassigned=True),
        )

    async def get_for_source(self, source_id: UUID) -> list[UnassignedFluxMeasurement]:
        return await self.select(
            "WHERE source_id = ? ORDER BY time",
            (str(source_id),),
            relation=self.observation_rows(unassigned=True),
        )

    async def move_to_source(self, *, source_id: UUID, target_source_id: UUID) -> None:
        async with self.connection.transaction() as db:
            for table in ("flux_measurements", "cutouts"):
                db.execute(
                    f"UPDATE {table} SET source_id = ? WHERE source_id = ? AND assignment = ?",
                    (
                        str(target_source_id),
                        str(source_id),
                        PhotometryAssignment.UNASSIGNED,
                    ),
                )

    async def delete(self, measurement_id: UUID) -> None:
        async with self.connection.transaction() as db:
            measurement = await self.get(measurement_id)
            if measurement.assignment != PhotometryAssignment.ASSIGNED:
                await self.remove(measurement_id=measurement_id)
                return

            for table in ("flux_measurements", "cutouts"):
                db.execute(
                    f"""UPDATE {table} SET assignment = ?
                        WHERE measurement_id = ? AND source_id = ? AND assignment = ?""",
                    (
                        PhotometryAssignment.DETACHED,
                        str(measurement_id),
                        str(measurement.source_id),
                        PhotometryAssignment.ASSIGNED,
                    ),
                )


class SQLiteCutoutStorage(SQLiteObservationStorage):
    table = "cutouts"
    model = Cutout
    not_found = CutoutNotFoundException
    json_columns = ("data",)
    schema = """
        CREATE TABLE IF NOT EXISTS cutouts (
            measurement_id TEXT PRIMARY KEY NOT NULL REFERENCES flux_measurements(measurement_id),
            source_id TEXT REFERENCES sources(source_id),
            assignment INTEGER NOT NULL DEFAULT 0,
            frequency INTEGER NOT NULL, module TEXT NOT NULL,
            data TEXT NOT NULL, time TEXT NOT NULL, units TEXT NOT NULL,
            flags INTEGER NOT NULL DEFAULT 0,
            flag_overrides INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (frequency, module) REFERENCES instruments(frequency, module)
        );
        CREATE INDEX IF NOT EXISTS idx_cutouts_source ON cutouts(source_id);
    """

    async def create(self, cutout: Cutout) -> UUID:
        async with self.connection.transaction():
            self.insert([cutout])
        return cutout.measurement_id

    async def create_batch(self, cutouts: list[Cutout], bulk_insert_mode=None) -> None:
        async with self.connection.transaction():
            self.insert(cutouts)

    async def retrieve_cutouts_for_source(
        self, source_id: UUID, *, unassigned: bool = False
    ) -> list[Cutout]:
        return await self.select(
            "WHERE source_id = ? ORDER BY time",
            (str(source_id),),
            relation=self.observation_rows(unassigned=unassigned),
        )

    async def retrieve_cutout(
        self, source_id: UUID, measurement_id: UUID, *, unassigned: bool = False
    ) -> Cutout:
        return await self.one(
            source_id=source_id,
            measurement_id=measurement_id,
            relation=self.observation_rows(unassigned=unassigned),
        )

    async def delete(self, measurement_id: UUID) -> None:
        await self.remove(measurement_id=measurement_id)
