from typing import Protocol
from uuid import UUID

from lightcurvedb.models import UnassignedFluxMeasurement


class ProvidesUnassignedFluxMeasurementStorage(Protocol):
    async def setup(self) -> None:
        """
        Set up the unassigned flux storage system.
        """

    async def create(self, measurement: UnassignedFluxMeasurement) -> UUID:
        """
        Insert an unassigned flux measurement.
        """
        ...

    async def get(self, measurement_id: UUID) -> UnassignedFluxMeasurement:
        """
        Retrieve an unassigned flux measurement by ID.
        """
        ...

    async def get_for_source(self, source_id: UUID) -> list[UnassignedFluxMeasurement]:
        """Read the candidate's detections by their review ID, including promoted flux."""
        ...

    async def move_to_source(self, *, source_id: UUID, target_source_id: UUID) -> None:
        """
        Move pending measurements and their cutouts to another candidate.
        """
        ...

    async def delete(self, measurement_id: UUID) -> None:
        """
        Delete an unassigned flux measurement by ID.
        """
        ...
