"""
PostgreSQL implementation of FluxMeasurementStorage protocol.
"""

import csv
import json
from collections import defaultdict
from io import BytesIO, StringIO
from typing import Literal
from uuid import UUID

import pyarrow as pa
import pyarrow.parquet as pq
import pydantic
from psycopg import AsyncCursor
from psycopg.errors import ForeignKeyViolation
from psycopg.rows import class_row
from uuid_extensions import uuid7

from lightcurvedb.config import settings
from lightcurvedb.models.flags import CATALOG_ASSIGNMENTS, PhotometryAssignment
from lightcurvedb.models.flux import FluxMeasurement
from lightcurvedb.storage.postgres.pooler import PostgresPoolUser
from lightcurvedb.storage.postgres.schema import (
    CATALOG_OBSERVATIONS,
    FLUX_INDEXES,
    FLUX_MEASUREMENTS_TABLE,
    REVIEW_OBSERVATIONS,
)
from lightcurvedb.storage.prototype.flux import ProvidesFluxMeasurementStorage


async def lock_candidate_flux(
    cur: AsyncCursor, measurement_id: UUID
) -> tuple[UUID, int, int | None] | None:
    """Lock the candidate detection and read its flux and optional cutout assignment."""
    await cur.execute(
        f"""SELECT flux.source_id, flux.assignment, cutouts.assignment
           FROM flux_measurements AS flux LEFT JOIN cutouts USING (measurement_id)
           WHERE flux.measurement_id = %s AND flux.{REVIEW_OBSERVATIONS}
           FOR UPDATE OF flux""",
        (measurement_id,),
    )
    return await cur.fetchone()


class PostgresFluxMeasurementStorage(
    PostgresPoolUser,
    ProvidesFluxMeasurementStorage,
):
    """
    PostgreSQL flux measurement storage with array aggregations.
    """

    async def setup(self) -> None:
        await self.setup_schema(FLUX_MEASUREMENTS_TABLE, FLUX_INDEXES)

    async def create(self, measurement: FluxMeasurement) -> UUID:
        """
        Insert single measurement.
        """

        query = """
            INSERT INTO flux_measurements (
                measurement_id, frequency, module, source_id, time, ra, dec,
                ra_uncertainty, dec_uncertainty,
                flux, flux_err, extra, flags, flag_overrides, assignment
            )
            VALUES (
                %(measurement_id)s, %(frequency)s, %(module)s, %(source_id)s, %(time)s,
                %(ra)s, %(dec)s, %(ra_uncertainty)s, %(dec_uncertainty)s,
                %(flux)s, %(flux_err)s, %(extra)s, %(flags)s, %(flag_overrides)s,
                %(assignment)s
            )
            RETURNING measurement_id 
        """
        with self.tracer.start_as_current_span("create_flux_measurement") as span:
            span.set_attribute("flux.num_measurements", 1)

            params = measurement.model_dump()

            if params["extra"] is not None:
                params["extra"] = json.dumps(params["extra"])

            async with self.cursor() as cur:
                await cur.execute(query, params)
                row = await cur.fetchone()
                if row is None:
                    raise ValueError("INSERT RETURNING measurement_id returned no row")
                return row[0]

    async def create_batch(
        self,
        measurements: list[FluxMeasurement],
        bulk_insert_mode: Literal["unnest", "json", "csv"] | None = None,
    ) -> None:
        """
        Bulk insert. Allows for over-ride of the dumper otherwise reads
        from the settings.
        """
        bulk_insert_mode = bulk_insert_mode or settings.bulk_insert_mode

        with self.tracer.start_as_current_span(
            "create_batch_flux_measurements"
        ) as span:
            span.set_attribute("flux.num_measurements", len(measurements))
            span.set_attribute("flux.bulk_insert_mode", bulk_insert_mode)

            if bulk_insert_mode == "json":
                return await self._insert_batch_data_json(measurements)
            elif bulk_insert_mode == "csv":
                return await self._insert_batch_data_copy_csv(measurements)
            else:
                with self.tracer.start_as_current_span("prepare_batch_data_for_unnest"):
                    data = defaultdict(list)

                    for measurement in measurements:
                        measurement_dict = measurement.model_dump()
                        if measurement_dict.get("measurement_id", None) is None:
                            measurement_dict["measurement_id"] = uuid7()
                        if measurement_dict["extra"] is not None:
                            measurement_dict["extra"] = json.dumps(
                                measurement_dict["extra"]
                            )
                        for key, value in measurement_dict.items():
                            data[key].append(value)

                return await self._insert_batch_data(data)

    async def _insert_batch_data_json(self, data: list[FluxMeasurement]) -> None:
        """
        Bulk insert using JSONB payload + jsonb_to_recordset.
        """
        ta = pydantic.TypeAdapter(list[FluxMeasurement])

        query = """
            INSERT INTO flux_measurements (
                measurement_id, frequency, module, source_id, time, ra, dec,
                ra_uncertainty, dec_uncertainty, flux, flux_err, extra, flags, flag_overrides,
                assignment
            )
            SELECT
                x.measurement_id,
                x.frequency,
                x.module,
                x.source_id,
                x.time,
                x.ra,
                x.dec,
                x.ra_uncertainty,
                x.dec_uncertainty,
                x.flux,
                x.flux_err,
                x.extra,
                x.flags,
                x.flag_overrides,
                x.assignment
            FROM jsonb_to_recordset(%(payload)s::jsonb) AS x(
                measurement_id uuid,
                frequency integer,
                module text,
                source_id uuid,
                time timestamptz,
                ra real,
                dec real,
                ra_uncertainty real,
                dec_uncertainty real,
                flux real,
                flux_err real,
                extra jsonb,
                flags bigint,
                flag_overrides bigint,
                assignment bigint
            )
        """

        async with self.cursor() as cur:
            with self.tracer.start_as_current_span(
                "prepare_batch_data_for_jsonb"
            ) as span:
                span.set_attribute("flux.num_measurements", len(data))
                payload = ta.dump_json(data).decode("utf-8")
                span.set_attribute("flux.payload_size_bytes", len(payload))

            await cur.execute(query, {"payload": payload})

        return []

    async def _insert_batch_data_copy_csv(self, data: list[FluxMeasurement]) -> None:
        """
        Bulk insert using CSV copy.
        """
        async with self.cursor() as cur:
            async with cur.copy(f"""
                COPY flux_measurements (
                    {", ".join(FluxMeasurement.model_fields)}
                )
                FROM STDIN WITH (FORMAT CSV)
                """) as copy:
                with self.tracer.start_as_current_span(
                    "prepare_batch_data_for_csv_copy"
                ) as span:
                    span.set_attribute("flux.num_measurements", len(data))
                    copy_buffer = StringIO()
                    writer = csv.writer(copy_buffer)
                    for row in data:
                        data_row = row.model_dump_sub_as_json()
                        writer.writerow(data_row.values())
                    span.set_attribute("flux.payload_size_bytes", copy_buffer.tell())
                    copy_buffer.seek(0)

                await copy.write(copy_buffer.read())

    async def _insert_batch_data(self, data: dict[str, list]) -> None:
        query = """
            INSERT INTO flux_measurements (
                measurement_id, frequency, module, source_id, time, ra,
                dec, ra_uncertainty, dec_uncertainty, flux, flux_err, extra, flags, flag_overrides,
                assignment
            ) SELECT * FROM UNNEST(
                %(measurement_id)s::uuid[],
                %(frequency)s::integer[],
                %(module)s::text[],
                %(source_id)s::uuid[],
                %(time)s::timestamptz[],
                %(ra)s::real[],
                %(dec)s::real[],
                %(ra_uncertainty)s::real[],
                %(dec_uncertainty)s::real[],
                %(flux)s::real[],
                %(flux_err)s::real[],
                %(extra)s::jsonb[],
                %(flags)s::bigint[],
                %(flag_overrides)s::bigint[],
                %(assignment)s::bigint[]
            )
        """

        async with self.cursor() as cur:
            await cur.execute(query, data)

    async def ingest_dataframe(
        self,
        parquet_bytes: BytesIO,
        parquet_ingest_mode: Literal["csv", "duckdb"] | None = None,
    ) -> None:
        """
        Insert a dataframe into flux measurements via parquet.
        """

        parquet_ingest_mode = parquet_ingest_mode or settings.parquet_ingest_mode

        with self.tracer.start_as_current_span(
            "ingest_flux_measurements_from_dataframe"
        ) as span:
            span.set_attribute("flux.parquet_ingest_mode", parquet_ingest_mode)
            table = pq.read_table(parquet_bytes)
            unknown = set(table.column_names).difference(FluxMeasurement.model_fields)
            if unknown:
                raise ValueError(f"Unknown flux columns: {', '.join(sorted(unknown))}")

            span.set_attribute("flux.num_measurements", len(table))
            if table.num_rows == 0:
                return

            if "assignment" in table.column_names:
                # A fractional input must not be rounded to a different review decision.
                table = table.set_column(
                    table.schema.get_field_index("assignment"),
                    "assignment",
                    table["assignment"].cast(pa.int64()),
                )

            if "measurement_id" not in table.column_names:
                table = table.append_column("measurement_id", pa.nulls(len(table)))
            for name in ("source_id", "measurement_id"):
                ids = []
                for value in table[name].to_pylist():
                    if value is None and name == "measurement_id":
                        value = uuid7()
                    elif isinstance(value, bytes):
                        value = UUID(bytes=value)
                    elif not isinstance(value, UUID):
                        value = UUID(str(value))
                    ids.append(str(value))
                table = table.set_column(
                    table.schema.get_field_index(name), name, pa.array(ids)
                )

            if "extra" in table.column_names and pa.types.is_struct(
                table["extra"].type
            ):
                metadata = [
                    json.dumps(value) if value is not None else None
                    for value in table["extra"].to_pylist()
                ]
                table = table.set_column(
                    table.schema.get_field_index("extra"),
                    "extra",
                    pa.array(metadata, type=pa.string()),
                )

            if parquet_ingest_mode == "duckdb":
                await self._ingest_dataframe_duckdb(table)
            else:
                await self._ingest_dataframe_csv(table)

    async def _ingest_dataframe_csv(self, table: pa.Table) -> None:
        """
        Copy the prepared flux rows into PostgreSQL as CSV.
        """
        import pyarrow.csv as pc

        async with self.cursor() as cur:
            async with cur.copy(f"""
                COPY flux_measurements (
                    {", ".join(table.column_names)}
                )
                FROM STDIN WITH (FORMAT CSV)
                """) as copy:
                for batch in table.to_batches(max_chunksize=128000):
                    sink = BytesIO()
                    pc.write_csv(
                        batch, sink, write_options=pc.WriteOptions(include_header=False)
                    )
                    sink.seek(0)

                    # async write into COPY stream
                    await copy.write(sink.read())

    async def _ingest_dataframe_duckdb(self, table: pa.Table) -> None:
        import duckdb

        con = duckdb.connect()  # ONE connection

        # register arrow table
        con.register("temp_flux_measurements_source", table)

        # load postgres extension
        con.execute("INSTALL postgres;")
        con.execute("LOAD postgres;")

        # attach postgres
        con.execute(f"""
            ATTACH '{self.pool.conninfo}' AS pg (TYPE postgres)
        """)

        # insert
        con.execute(f"""
            INSERT INTO pg.flux_measurements (
                    {", ".join(table.column_names)}
            )
            SELECT * FROM temp_flux_measurements_source
        """)

    async def get(self, measurement_id: UUID) -> FluxMeasurement:
        """
        Get a flux measurement by ID.
        """
        query = f"""
            SELECT *
            FROM flux_measurements
            WHERE measurement_id = %(measurement_id)s AND {CATALOG_OBSERVATIONS}
        """

        with self.tracer.start_as_current_span("get_flux_measurement") as span:
            span.set_attribute("flux.measurement_id", str(measurement_id))
            async with self.cursor(row_factory=class_row(FluxMeasurement)) as cur:
                await cur.execute(query, {"measurement_id": measurement_id})
                row = await cur.fetchone()
                if row is None:
                    from lightcurvedb.models.exceptions import (
                        FluxMeasurementNotFoundException,
                    )

                    raise FluxMeasurementNotFoundException(
                        f"FluxMeasurement {measurement_id} not found"
                    )
                return row

    async def get_all_for_source(self, source_id: UUID) -> list[FluxMeasurement]:
        """
        Retrieve all flux measurements for a given source.
        """
        query = f"""
            SELECT *
            FROM flux_measurements
            WHERE source_id = %(source_id)s AND {CATALOG_OBSERVATIONS}
        """

        with self.tracer.start_as_current_span(
            "get_all_flux_measurements_for_source"
        ) as span:
            span.set_attribute("flux.source_id", str(source_id))
            async with self.cursor(row_factory=class_row(FluxMeasurement)) as cur:
                await cur.execute(query, {"source_id": source_id})
                rows = await cur.fetchall()
                return rows

    async def delete(self, measurement_id: UUID) -> None:
        """Remove catalog photometry, retaining the original candidate detection."""
        with self.tracer.start_as_current_span("delete_flux_measurement") as span:
            span.set_attribute("flux.measurement_id", str(measurement_id))
            async with self.connect() as conn, conn.transaction(), conn.cursor() as cur:
                observation = await lock_candidate_flux(cur, measurement_id)
                if observation is None:
                    await cur.execute(
                        """DELETE FROM flux_measurements
                           WHERE measurement_id = %s AND assignment IN (%s, %s)""",
                        (
                            measurement_id,
                            PhotometryAssignment.FORCED,
                            PhotometryAssignment.DETACHED,
                        ),
                    )
                    return

                source_id, assignment, cutout_assignment = observation
                if assignment != PhotometryAssignment.ASSIGNED:
                    return
                if cutout_assignment in CATALOG_ASSIGNMENTS:
                    raise ForeignKeyViolation(
                        f"Cutout still references measurement {measurement_id}"
                    )

                await cur.execute(
                    """UPDATE flux_measurements SET assignment = %s
                       WHERE measurement_id = %s AND source_id = %s AND assignment = %s""",
                    (
                        PhotometryAssignment.UNASSIGNED,
                        measurement_id,
                        source_id,
                        PhotometryAssignment.ASSIGNED,
                    ),
                )
