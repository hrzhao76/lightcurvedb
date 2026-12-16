"""
PostgreSQL implementation of unassigned flux measurement storage.
"""

from uuid import UUID

from psycopg import AsyncCursor
from psycopg.errors import ForeignKeyViolation
from psycopg.rows import class_row

from lightcurvedb.models import UnassignedFluxMeasurement
from lightcurvedb.models.exceptions import UnassignedFluxMeasurementNotFoundException
from lightcurvedb.models.flags import PhotometryAssignment
from lightcurvedb.storage.postgres.flux import (
    PostgresFluxMeasurementStorage,
    lock_candidate_flux,
)
from lightcurvedb.storage.postgres.schema import REVIEW_OBSERVATIONS
from lightcurvedb.storage.prototype.unassigned_flux import (
    ProvidesUnassignedFluxMeasurementStorage,
)


async def move_candidate_observations(
    cursor: AsyncCursor, source_id: UUID, target_source_id: UUID
) -> None:
    """Reassign pending flux measurements and cutouts within the caller's transaction."""
    for table in ("flux_measurements", "cutouts"):
        await cursor.execute(
            f"UPDATE {table} SET source_id = %s WHERE source_id = %s AND assignment = %s",
            (target_source_id, source_id, PhotometryAssignment.UNASSIGNED),
        )


class PostgresUnassignedFluxMeasurementStorage(
    ProvidesUnassignedFluxMeasurementStorage
):
    """
    PostgreSQL storage for measurements awaiting cross-match review.
    """

    def __init__(self, fluxes: PostgresFluxMeasurementStorage):
        self.fluxes = fluxes

    async def setup(self) -> None:
        """Candidate measurements use the flux storage schema."""

    async def create(self, measurement: UnassignedFluxMeasurement) -> UUID:
        """Store an observation with its supplied assignment state."""
        return await self.fluxes.create(measurement)

    async def get(self, measurement_id: UUID) -> UnassignedFluxMeasurement:
        """
        Retrieve an unassigned flux measurement by ID.
        """
        query = f"""
            SELECT *
            FROM flux_measurements
            WHERE measurement_id = %(measurement_id)s AND {REVIEW_OBSERVATIONS}
        """

        with self.fluxes.tracer.start_as_current_span(
            "get_unassigned_flux_measurement"
        ) as span:
            span.set_attribute("unassigned_flux.measurement_id", str(measurement_id))

            async with self.fluxes.cursor(
                row_factory=class_row(UnassignedFluxMeasurement)
            ) as cur:
                await cur.execute(query, {"measurement_id": measurement_id})
                row = await cur.fetchone()

            if row is None:
                raise UnassignedFluxMeasurementNotFoundException(
                    f"Unassigned flux measurement {measurement_id} not found"
                )
            return row

    async def get_for_source(self, source_id: UUID) -> list[UnassignedFluxMeasurement]:
        """
        Retrieve all unassigned flux measurements for a source.
        """
        query = f"""
            SELECT *
            FROM flux_measurements
            WHERE source_id = %(source_id)s AND {REVIEW_OBSERVATIONS}
            ORDER BY time, measurement_id
        """

        with self.fluxes.tracer.start_as_current_span(
            "get_unassigned_flux_measurements_for_source"
        ) as span:
            span.set_attribute("unassigned_source.source_id", str(source_id))

            async with self.fluxes.cursor(
                row_factory=class_row(UnassignedFluxMeasurement)
            ) as cur:
                await cur.execute(query, {"source_id": source_id})
                return await cur.fetchall()

    async def move_to_source(self, *, source_id: UUID, target_source_id: UUID) -> None:
        """
        Reassign every measurement from one unassigned source to another.
        """

        with self.fluxes.tracer.start_as_current_span(
            "move_unassigned_flux_measurements"
        ) as span:
            span.set_attribute("unassigned_source.source_id", str(source_id))
            span.set_attribute(
                "unassigned_source.target_source_id", str(target_source_id)
            )

            async with self.fluxes.cursor() as cur:
                await move_candidate_observations(cur, source_id, target_source_id)

    async def delete(self, measurement_id: UUID) -> None:
        """
        Remove a candidate measurement, retaining the catalog row after promotion.
        """
        with self.fluxes.tracer.start_as_current_span(
            "delete_unassigned_flux_measurement"
        ) as span:
            span.set_attribute("unassigned_flux.measurement_id", str(measurement_id))
            async with (
                self.fluxes.connect() as conn,
                conn.transaction(),
                conn.cursor() as cur,
            ):
                observation = await lock_candidate_flux(cur, measurement_id)
                if observation is None:
                    raise UnassignedFluxMeasurementNotFoundException(
                        f"Unassigned flux measurement {measurement_id} not found"
                    )

                source_id, assignment, cutout_assignment = observation
                if assignment != PhotometryAssignment.ASSIGNED:
                    if cutout_assignment is not None:
                        raise ForeignKeyViolation(
                            f"Cutout still references measurement {measurement_id}"
                        )
                    await cur.execute(
                        """DELETE FROM flux_measurements
                           WHERE measurement_id = %s AND source_id = %s AND assignment = %s""",
                        (measurement_id, source_id, assignment),
                    )
                    return

                for table in ("cutouts", "flux_measurements"):
                    await cur.execute(
                        f"""UPDATE {table} SET assignment = %s
                            WHERE measurement_id = %s AND source_id = %s AND assignment = %s""",
                        (
                            PhotometryAssignment.DETACHED,
                            measurement_id,
                            source_id,
                            PhotometryAssignment.ASSIGNED,
                        ),
                    )
