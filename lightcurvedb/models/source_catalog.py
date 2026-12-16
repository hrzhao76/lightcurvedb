"""Physical catalog records in degrees, mJy, and UTC."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field, field_validator
from uuid_extensions import uuid7

from lightcurvedb.models.source import Source


class SolarSystemObject(BaseModel):
    """Time-independent attributes of a solar system object.

    `sso_id` is the SO identifier shared by all of the object's ephemeris
    points. `mpc_id` is the Minor Planet Center identifier, when available.
    `monitored` selects the object for monitoring and `pointing` selects it
    as a pointing calibrator. Both flags default to false.
    """

    sso_id: UUID = Field(default_factory=uuid7)
    name: str
    mpc_id: int | None = None
    monitored: bool = False
    pointing: bool = False


class EphemerisPoint(BaseModel):
    """One position in a solar system object's ephemeris.

    `ephem_id` identifies this point and `sso_id` identifies the object.
    `time` requires a UTC offset and is stored in UTC. At that instant,
    `ra_deg` and `dec_deg` give the ICRS position in [0, 360) and [-90, 90]
    degrees respectively. `flux_mjy` is the optional flux density in mJy.
    """

    ephem_id: UUID = Field(default_factory=uuid7)
    sso_id: UUID
    time: datetime
    ra_deg: float = Field(ge=0, lt=360)
    dec_deg: float = Field(ge=-90, le=90)
    flux_mjy: float | None = None

    @field_validator("time")
    @classmethod
    def normalize_time(cls, value: datetime) -> datetime:
        if value.utcoffset() is None:
            raise ValueError("Ephemeris time needs a UTC offset")
        return value.astimezone(UTC)


class EphemerisRecord(EphemerisPoint):
    """One ephemeris point with its parent object's name and Minor Planet Center number."""

    name: str
    mpc_id: int | None


class AstroqueryService(BaseModel):
    """An Astroquery service available for remote catalog lookups.

    The service has a unique SO identifier, a name and a JSON configuration
    used to construct queries.
    """

    service_id: UUID = Field(default_factory=uuid7)
    name: str
    config: dict[str, Any]


SOURCE_TABLES = {
    "sources": (Source, ("source_id",)),
    "solarsystem_objects": (SolarSystemObject, ("sso_id",)),
    "moving_sources": (EphemerisPoint, ("ephem_id",)),
    "astroquery_services": (AstroqueryService, ("service_id",)),
}
