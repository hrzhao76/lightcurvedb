from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from lightcurvedb.models import Source
from lightcurvedb.models.source_catalog import (
    AstroqueryService,
    EphemerisRecord,
    SolarSystemObject,
)


class ProvidesSourceStorage(Protocol):
    async def setup(self) -> None:
        """
        Set up the source storage system (e.g. create the tables).
        """

    async def create(self, source: Source) -> UUID:
        """
        Create a new source and return its ID.
        """
        ...

    async def create_batch(self, sources: list[Source]) -> list[UUID]:
        """
        Bulk insert sources, returns created source IDs.
        """
        ...

    async def get(self, source_id: UUID) -> Source:
        """
        Retrieve source details by ID.
        """
        ...

    async def get_by_socat_id(self, socat_id: UUID) -> Source:
        """
        Retrieve source details by SoCat ID.
        """
        ...

    async def get_all(self) -> list[Source]:
        """
        Retrieve all sources.
        """
        ...

    async def update(self, source: Source) -> None:
        """Replace a source's stored fields, preserving its identity."""
        ...

    async def delete(self, source_id: UUID) -> None:
        """
        Delete a source by ID.
        """
        ...

    async def get_in_bounds(
        self, ra_min: float, ra_max: float, dec_min: float, dec_max: float
    ) -> list[Source]:
        """
        Retrieve sources within specified RA/Dec bounds.
        """
        ...

    async def fixed_sources(
        self,
        *,
        source_id: UUID | None = None,
        bounds: tuple[float, float, float, float] | None = None,
        flag: Literal["pointing", "monitored"] | None = None,
    ) -> list[Source]:
        """Select fixed sources by SO ID, observing flag, or inclusive (RA min, RA max, Dec min, Dec max) in degrees."""
        ...

    async def update_fixed(self, source_id: UUID, changes: dict) -> Source:
        """Change the supplied fields of a stationary source."""
        ...

    async def delete_fixed(self, source_id: UUID, missing_ok: bool = False) -> None:
        """Delete a stationary catalog source."""
        ...

    async def create_sso(self, obj: SolarSystemObject) -> SolarSystemObject: ...

    async def find_ssos(
        self,
        *,
        sso_id: UUID | None = None,
        name: str | None = None,
        mpc_id: int | None = None,
    ) -> list[SolarSystemObject]: ...

    async def update_sso(self, sso_id: UUID, changes: dict) -> SolarSystemObject: ...

    async def delete_sso(self, sso_id: UUID, missing_ok: bool = False) -> None: ...

    async def moving_objects(
        self,
        start: datetime,
        end: datetime,
        *,
        bounds: tuple[float, float, float, float] | None = None,
        flag: Literal["pointing", "monitored"] | None = None,
    ) -> list[SolarSystemObject]:
        """Find objects with ephemerides in an inclusive ICRS and UTC window."""
        ...

    async def points(
        self,
        *,
        ephem_id: UUID | None = None,
        sso_id: UUID | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[EphemerisRecord]:
        """Return ephemeris samples with the parent object's current identity."""
        ...

    async def save_ephemeris(
        self,
        fields: dict,
        *,
        existing_id: UUID | None = None,
        name: str | None = None,
        mpc_id: int | None = None,
    ) -> EphemerisRecord:
        """Register or update one position, checking its parent identifiers."""
        ...

    async def delete_ephemeris(
        self, ephem_id: UUID, missing_ok: bool = False
    ) -> None: ...

    async def create_service(self, service: AstroqueryService) -> AstroqueryService: ...

    async def find_services(
        self, *, service_id: UUID | None = None, name: str | None = None
    ) -> list[AstroqueryService]: ...

    async def update_service(
        self, service_id: UUID, changes: dict
    ) -> AstroqueryService: ...

    async def delete_service(
        self, service_id: UUID, missing_ok: bool = False
    ) -> None: ...
