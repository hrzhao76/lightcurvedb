"""
Prototype for cutout storage interactions
"""

from typing import Literal, Protocol
from uuid import UUID

from lightcurvedb.models import Cutout


class ProvidesCutoutStorage(Protocol):
    async def setup(self) -> None:
        """
        Set up the cutout storage system (e.g. create the tables).
        """
        ...

    async def create(self, cutout: Cutout) -> UUID:
        """
        Store a cutout for a given source and band.
        """
        ...

    async def create_batch(
        self,
        cutouts: list[Cutout],
        bulk_insert_mode: Literal["text", "json", "csv", "rowwise"] | None = None,
    ) -> None:
        """
        Store a cutout for a given source and band.
        """
        ...

    async def retrieve_cutouts_for_source(
        self, source_id: UUID, *, unassigned: bool = False
    ) -> list[Cutout]:
        """Retrieve catalog cutouts, or the review history for a candidate ID."""
        ...

    async def retrieve_cutout(
        self, source_id: UUID, measurement_id: UUID, *, unassigned: bool = False
    ) -> Cutout:
        """Retrieve a cutout by measurement ID in its catalog or candidate history."""
        ...

    async def delete(self, measurement_id: UUID) -> None:
        """
        Delete a cutout by ID.
        """
        ...
