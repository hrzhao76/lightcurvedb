"""
Catalog selections for fixed sources, solar system ephemerides and query services.

The SQL backends and the Parquet backend share these selections. Each provider
executes the query with its own parameter markers and returns named columns.
"""

import json
from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from sqlite3 import Row
from typing import Any, Literal, overload
from uuid import UUID

from pydantic import BaseModel

from lightcurvedb.models.exceptions import CatalogNotFound
from lightcurvedb.models.source import Source, signed_ra
from lightcurvedb.models.source_catalog import (
    AstroqueryService,
    EphemerisPoint,
    EphemerisRecord,
    SolarSystemObject,
)

FIXED_SOURCE_FILTER = """
    NOT is_unassigned AND ra IS NOT NULL AND dec IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM solarsystem_objects
        WHERE sso_id = sources.source_id OR sso_id = sources.socat_id
    )
"""


def source_record(row: Mapping[str, Any]) -> Source:
    """Read a source row, decoding JSON metadata and properties stored as text."""
    values = dict(row)
    for name in ("extra", "properties"):
        if isinstance(values[name], str):
            values[name] = json.loads(values[name])

    return Source.model_validate(values)


def service_record(row: Mapping[str, Any]) -> AstroqueryService:
    """Read an Astroquery service, decoding its configuration if stored as text."""
    values = dict(row)
    if isinstance(values["config"], str):
        values["config"] = json.loads(values["config"])

    return AstroqueryService.model_validate(values)


@overload
def patched_record(record: Source, changes: dict[str, Any], key: str) -> Source: ...


@overload
def patched_record(
    record: SolarSystemObject, changes: dict[str, Any], key: str
) -> SolarSystemObject: ...


@overload
def patched_record(
    record: EphemerisPoint, changes: dict[str, Any], key: str
) -> EphemerisPoint: ...


@overload
def patched_record(
    record: AstroqueryService, changes: dict[str, Any], key: str
) -> AstroqueryService: ...


def patched_record(record: BaseModel, changes: dict[str, Any], key: str) -> BaseModel:
    """
    Apply a patch to a fetched record and validate it against the record's model.

    A patch must include at least one declared field, preserve the primary key
    and retain both sky coordinates on a fixed source.
    """

    if not changes:
        raise ValueError("At least one field must be provided to update the entry")
    if key in changes or not changes.keys() <= type(record).model_fields.keys():
        raise ValueError("Only non-key fields of the source record can be updated")

    if isinstance(record, Source) and any(
        name in changes and changes[name] is None for name in ("ra", "dec")
    ):
        raise ValueError("A fixed source requires both sky coordinates")

    return type(record).model_validate(record.model_dump(exclude_unset=True) | changes)


def ephemeris_record(
    point: EphemerisPoint,
    parent: SolarSystemObject,
    name: str | None,
    mpc_id: int | None,
) -> EphemerisRecord:
    """
    Attach the parent's current name and Minor Planet Center number to a sample.

    Raise ValueError if either supplied identifier disagrees with the parent.
    """

    if (name is not None and name != parent.name) or (
        mpc_id is not None and mpc_id != parent.mpc_id
    ):
        raise ValueError("Identifiers do not match the ephemeris parent object")

    return EphemerisRecord(**point.model_dump(), name=parent.name, mpc_id=parent.mpc_id)


def updated_ephemeris(
    row: Mapping[str, Any] | Row, changes: dict[str, Any]
) -> EphemerisPoint:
    """
    Restore a stored sample and apply changes to its non-key fields.

    An empty patch preserves the sample for a check of its parent identifiers.
    """

    point = EphemerisPoint.model_validate(dict(row))
    return patched_record(point, changes, "ephem_id") if changes else point


def utc_timestamp(value: datetime) -> str:
    """Format UTC with microsecond precision, treating a naive datetime as UTC."""
    if value.utcoffset() is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat(" ", timespec="microseconds")


class SourceQueries(ABC):
    """
    Select source catalog records through a backend's parameterized read method.

    A sky box can cross the RA wrap. Bounds spanning 360 degrees or more
    include all right ascensions. Fixed sources store signed RA in [-180, 180),
    while ephemeris positions use [0, 360).
    """

    marker = "?"

    @abstractmethod
    async def read_source_rows(
        self, statement: str, parameters: Sequence[object]
    ) -> list[dict[str, Any]]:
        """Execute a catalog query with positional parameters and return named rows."""

    def sky_bounds(
        self, bounds: tuple[float, float, float, float], *, moving: bool
    ) -> tuple[str, list[float]]:
        """Build an inclusive ICRS box predicate using the stored RA convention."""
        ra_min, ra_max, dec_min, dec_max = bounds
        ra, dec = ("ra_deg", "dec_deg") if moving else ("ra", "dec")
        declination = f"{dec} BETWEEN {self.marker} AND {self.marker}"

        if abs(ra_max - ra_min) < 360:
            if moving:
                ra_min, ra_max = ra_min % 360, ra_max % 360
            else:
                ra_min, ra_max = signed_ra(ra_min), signed_ra(ra_max)

            join = "OR" if ra_min > ra_max else "AND"
            right_ascension = f"({ra} >= {self.marker} {join} {ra} <= {self.marker})"
            predicate = f"{right_ascension} AND {declination}"
            return predicate, [ra_min, ra_max, dec_min, dec_max]

        return declination, [dec_min, dec_max]

    async def fixed_sources(
        self,
        *,
        source_id: UUID | None = None,
        bounds: tuple[float, float, float, float] | None = None,
        flag: Literal["monitored", "pointing"] | None = None,
    ) -> list[Source]:
        """
        Select fixed sources in source ID order.

        A fixed catalog source has both coordinates and neither its native ID nor its
        SOCat alias identifies a registered solar system object.

        Parameters
        ----------
        source_id : UUID, optional
            Native source ID.
        bounds : tuple of float, optional
            Inclusive (RA min, RA max, Dec min, Dec max) in ICRS degrees.
        flag : {"monitored", "pointing"}, optional
            Require the specified observing flag.
        """

        predicates = [FIXED_SOURCE_FILTER]
        parameters: list[object] = []

        if source_id is not None:
            predicates.append(f"source_id = {self.marker}")
            parameters.append(str(source_id))

        if bounds is not None:
            sky, coordinates = self.sky_bounds(bounds, moving=False)
            predicates.append(sky)
            parameters.extend(coordinates)

        if flag is not None:
            if flag not in ("monitored", "pointing"):
                raise ValueError(f"Unknown observing flag {flag}")
            predicates.append(flag)

        query = f"""
            SELECT * FROM sources
            WHERE {" AND ".join(predicates)}
            ORDER BY source_id
        """

        rows = await self.read_source_rows(query, parameters)
        return [source_record(row) for row in rows]

    async def find_ssos(
        self,
        *,
        sso_id: UUID | None = None,
        name: str | None = None,
        mpc_id: int | None = None,
    ) -> list[SolarSystemObject]:
        """Find solar system objects matching all identifiers, in SSO ID order."""
        predicates = []
        parameters: list[object] = []

        if sso_id is not None:
            predicates.append(f"sso_id = {self.marker}")
            parameters.append(str(sso_id))
        if name is not None:
            predicates.append(f"name = {self.marker}")
            parameters.append(name)
        if mpc_id is not None:
            predicates.append(f"mpc_id = {self.marker}")
            parameters.append(mpc_id)

        where = "WHERE " + " AND ".join(predicates) if predicates else ""
        query = f"""
            SELECT * FROM solarsystem_objects
            {where}
            ORDER BY sso_id
        """

        rows = await self.read_source_rows(query, parameters)
        return [SolarSystemObject.model_validate(row) for row in rows]

    async def moving_objects(
        self,
        start: datetime,
        end: datetime,
        *,
        bounds: tuple[float, float, float, float] | None = None,
        flag: Literal["monitored", "pointing"] | None = None,
    ) -> list[SolarSystemObject]:
        """
        Find objects with at least one ephemeris sample in the requested window.

        Parameters
        ----------
        start, end : datetime
            Inclusive bounds in chronological order. Supply two offset-aware
            datetimes or two naive UTC datetimes.
        bounds : tuple of float, optional
            Inclusive (RA min, RA max, Dec min, Dec max) in ICRS degrees.
            The time and position constraints apply to the same sample.
        flag : {"monitored", "pointing"}, optional
            Require the specified flag on the parent object.

        Returns
        -------
        list of SolarSystemObject
            Each matching object once, in SSO ID order.
        """

        if start > end:
            raise ValueError("Start time must not exceed end time")

        predicates = [f"time BETWEEN {self.marker} AND {self.marker}"]
        parameters: list[object] = [utc_timestamp(start), utc_timestamp(end)]

        if bounds is not None:
            sky, coordinates = self.sky_bounds(bounds, moving=True)
            predicates.append(sky)
            parameters.extend(coordinates)

        observing_flag = ""
        if flag is not None:
            if flag not in ("monitored", "pointing"):
                raise ValueError(f"Unknown observing flag {flag}")
            observing_flag = f"AND {flag}"

        query = f"""
            SELECT * FROM solarsystem_objects
            WHERE sso_id IN (
                SELECT sso_id FROM moving_sources
                WHERE {" AND ".join(predicates)}
            ) {observing_flag}
            ORDER BY sso_id
        """

        rows = await self.read_source_rows(query, parameters)
        return [SolarSystemObject.model_validate(row) for row in rows]

    async def points(
        self,
        *,
        ephem_id: UUID | None = None,
        sso_id: UUID | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[EphemerisRecord]:
        """
        Read ephemeris samples with the parent object's current name and MPC number.

        Supply either a sample ID or its parent SSO ID. Optional start and end
        times form an inclusive interval and must both be offset-aware or both
        be naive UTC. Results are ordered by time and then ephemeris ID. An
        object with no matching samples gives an empty list.

        Raises
        ------
        CatalogNotFound
            If a specific ephemeris ID has no match within the supplied bounds.
        ValueError
            If both or neither ID is supplied, or time bounds are incomplete or reversed.
        """

        if (ephem_id is None) == (sso_id is None):
            raise ValueError("Select ephemeris points by either ephem_id or sso_id")

        if ephem_id is not None:
            predicates = [f"point.ephem_id = {self.marker}"]
            parameters = [str(ephem_id)]
        else:
            predicates = [f"point.sso_id = {self.marker}"]
            parameters = [str(sso_id)]

        if start is not None or end is not None:
            if start is None or end is None or start > end:
                raise ValueError("Supply both time bounds in chronological order")
            predicates.append(f"point.time BETWEEN {self.marker} AND {self.marker}")
            parameters.extend((utc_timestamp(start), utc_timestamp(end)))

        query = f"""
            SELECT point.*, parent.name, parent.mpc_id
            FROM moving_sources AS point
            JOIN solarsystem_objects AS parent USING (sso_id)
            WHERE {" AND ".join(predicates)}
            ORDER BY point.time, point.ephem_id
        """

        rows = await self.read_source_rows(query, parameters)
        if ephem_id is not None and not rows:
            raise CatalogNotFound(f"No ephemeris with ID {ephem_id}")

        return [EphemerisRecord.model_validate(row) for row in rows]

    async def find_services(
        self, *, service_id: UUID | None = None, name: str | None = None
    ) -> list[AstroqueryService]:
        """Find services matching the supplied ID and name, in service ID order."""
        predicates = []
        parameters = []

        if service_id is not None:
            predicates.append(f"service_id = {self.marker}")
            parameters.append(str(service_id))
        if name is not None:
            predicates.append(f"name = {self.marker}")
            parameters.append(name)

        where = "WHERE " + " AND ".join(predicates) if predicates else ""
        query = f"""
            SELECT * FROM astroquery_services
            {where}
            ORDER BY service_id
        """

        rows = await self.read_source_rows(query, parameters)
        return [service_record(row) for row in rows]
