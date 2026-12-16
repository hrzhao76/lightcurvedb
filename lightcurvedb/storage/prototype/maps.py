"""Operations on registered maps, time-ordered observations and processing results."""

from collections.abc import Sequence
from datetime import datetime
from typing import Literal, Protocol, overload
from uuid import UUID

from astropy.coordinates import ICRS
from pydantic import BaseModel

from lightcurvedb.models.mapcat import (
    DepthOneCoadd,
    DepthOneMap,
    MapRecord,
    TODDepthOne,
)

TimeBinning = Literal["restrictive", "loose", "left-bound", "right-bound"]


class MapInterval(BaseModel):
    """A depth-one map's observing interval and frequency channel."""

    map_id: UUID
    frequency: str
    start_time: datetime
    stop_time: datetime


class ProvidesMapStorage(Protocol):
    """Store typed map records and select maps by coverage, time or input observations."""

    async def setup(self) -> None: ...

    async def create(self, record: MapRecord) -> MapRecord:
        """Insert a record and return it with any assigned identifier."""
        ...

    async def update(self, record: MapRecord) -> MapRecord:
        """Replace a record identified by the primary key in the model."""
        ...

    async def delete(self, model: type[MapRecord], **key: UUID | int | str) -> None:
        """Delete a record by its complete primary key."""
        ...

    async def get(self, model: type[MapRecord], **key: UUID | int | str) -> MapRecord:
        """Get one record by its complete primary key."""
        ...

    async def find(self, model: type[MapRecord], **filters: object) -> list[MapRecord]:
        """List records matching the supplied fields, in primary-key order."""
        ...

    @overload
    async def maps_by_coverage(self, position: ICRS) -> list[DepthOneMap]: ...

    @overload
    async def maps_by_coverage(self, position: list[ICRS]) -> list[list[DepthOneMap]]:
        """Return the maps registered in the ten-degree tile of each sky position."""
        ...

    async def maps_by_observations(
        self, obs_ids: Sequence[str]
    ) -> tuple[dict[str, list[DepthOneMap]], list[str]]:
        """Group maps by observation ID and list registered observations without maps."""
        ...

    async def observations_for_map(self, map_id: UUID) -> list[TODDepthOne]:
        """Return the input observations for one depth-one map, ordered by TOD ID."""
        ...

    async def coadd_tube_slots(self, coadd_id: UUID) -> list[str]:
        """Return the distinct optics tubes of the depth-one maps in this coadd."""
        ...

    async def map_time_range(self) -> tuple[datetime, datetime] | None:
        """Return the earliest depth-one map start and latest stop, or None if empty."""
        ...

    async def map_intervals(
        self,
        *,
        frequencies: Sequence[str],
        tube_slots: Sequence[str],
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[MapInterval]:
        """Return matching depth-one intervals in start order, with start in [start, end)."""
        ...

    async def select_maps(
        self,
        model: type[DepthOneMap | DepthOneCoadd],
        *,
        frequency: str | None = None,
        tube_slot: str | None = None,
        coadd_type: str | None = None,
        ids: Sequence[UUID] = (),
        start: datetime | None = None,
        end: datetime | None = None,
        time_binning: TimeBinning = "left-bound",
        tiles: Sequence[tuple[int, int]] = (),
    ) -> list[DepthOneMap | DepthOneCoadd]:
        """Select maps for processing in start-time order with a half-open window."""
        ...
