"""Catalog source models and their native database representation."""

import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import astropy.units as u
import uuid7
from astropy.coordinates import ICRS
from astropy.time import Time
from astropydantic import AstroPydanticICRS, AstroPydanticQuantity, AstroPydanticTime
from pydantic import BaseModel, Field


def utc_datetime(time: Time) -> datetime:
    """Convert an Astropy time to the UTC datetime used for ephemeris queries.

    Times in other scales, including TDB, are converted to UTC first.
    """
    return time.utc.to_datetime(timezone=UTC)


class RegisteredSource(BaseModel):
    """Base class for registered sources.

    Attributes
    ----------
    position : AstroPydanticICRS
        Position of the source in ICRS coordinates.
    flux : AstroPydanticQuantity | None
        Optional reference flux density, stored in mJy.
    """

    position: AstroPydanticICRS
    flux: AstroPydanticQuantity | None = None


class RegisteredFixedSource(RegisteredSource):
    """A source with fixed right ascension and declination.

    Attributes
    ----------
    source_id : UUID
        Unique source identifier internal to SO.
    name : str | None
        Optional name of the source.
    monitored : bool
        Whether the source is flagged for monitoring. Defaults to false.
    pointing : bool
        Whether the source is flagged as a pointing calibrator. Defaults to false.
    variable : bool
        Whether the source is variable.
    extra, properties : dict | None
        Additional source metadata and stored properties, respectively.
    """

    source_id: UUID
    name: str | None
    monitored: bool = False
    pointing: bool = False
    variable: bool = False
    extra: dict[str, Any] | None = None
    properties: dict[str, Any] | None = None

    def __setstate__(self, state):
        """Restore catalog pickles created before these observation fields existed."""
        super().__setstate__(state)
        for name in ("variable", "extra", "properties"):
            self.__dict__.setdefault(name, type(self).model_fields[name].default)


class RegisteredMovingSource(RegisteredSource):
    """One time, right ascension and declination in a moving object's ephemeris.

    Each point refers to a SolarSystemObject, which holds the object's
    persistent identity. Position and optional flux refer to this instant.

    Attributes
    ----------
    ephem_id : UUID
        Unique identifier of the ephemeris point.
    sso_id : UUID
        SO's internal identifier for the solar system object.
    MPC_id : int | None
        Minor Planet Center identifier of the object, when available.
    time : AstroPydanticTime
        Time of the ephemeris point.
    name : str | None
        Name of the object.
    """

    ephem_id: UUID
    sso_id: UUID
    MPC_id: int | None
    time: AstroPydanticTime
    name: str | None

    @classmethod
    def from_row(cls, row: dict):
        time = row["time"]
        if isinstance(time, str):
            time = datetime.fromisoformat(time)
        return cls(
            ephem_id=row["ephem_id"],
            sso_id=row["sso_id"],
            MPC_id=row["mpc_id"],
            name=row["name"],
            position=ICRS(ra=row["ra_deg"] * u.deg, dec=row["dec_deg"] * u.deg),
            time=Time(time),
            flux=row["flux_mjy"] * u.mJy if row["flux_mjy"] is not None else None,
        )


class SolarSystemObject(BaseModel):
    """Time-independent attributes of a solar system object.

    Attributes
    ----------
    sso_id : UUID
        SO's internal identifier for the object.
    MPC_id : int | None
        Minor Planet Center identifier, when available.
    name : str
        Name of the object.
    monitored : bool
        Whether the object is flagged for monitoring. Defaults to false.
    pointing : bool
        Whether the object is flagged as a pointing calibrator. Defaults to false.
    """

    sso_id: UUID
    MPC_id: int | None
    name: str
    monitored: bool = False
    pointing: bool = False

    @classmethod
    def from_row(cls, row: dict):
        return cls(MPC_id=row["mpc_id"], **row)


class FixedSourceRow(BaseModel):
    """A fixed source in database units, including optional user metadata."""

    source_id: UUID = Field(default_factory=uuid7.create)
    name: str | None = None
    ra_deg: float = Field(ge=0, lt=360)
    dec_deg: float = Field(ge=-90, le=90)
    flux_mjy: float | None = None
    monitored: bool = False
    pointing: bool = False
    variable: bool = False
    extra: dict[str, Any] | None = None
    properties: dict[str, Any] | None = None

    @classmethod
    def from_source(cls, source: RegisteredFixedSource):
        return cls(
            source_id=source.source_id,
            name=source.name,
            ra_deg=source.position.ra.deg,
            dec_deg=source.position.dec.deg,
            flux_mjy=source.flux.to_value(u.mJy) if source.flux is not None else None,
            monitored=source.monitored,
            pointing=source.pointing,
            variable=source.variable,
            extra=source.extra,
            properties=source.properties,
        )

    @classmethod
    def from_row(cls, row):
        values = dict(row)
        values["ra_deg"] = values.pop("ra") % 360
        values["dec_deg"] = values.pop("dec")
        for key in ("extra", "properties"):
            if isinstance(values.get(key), str):
                values[key] = json.loads(values[key])
        return cls(**values)

    def to_model(self) -> RegisteredFixedSource:
        """Return the catalog source with its ICRS position and flux in mJy."""
        return RegisteredFixedSource(
            source_id=self.source_id,
            name=self.name,
            position=ICRS(ra=self.ra_deg * u.deg, dec=self.dec_deg * u.deg),
            flux=self.flux_mjy * u.mJy if self.flux_mjy is not None else None,
            monitored=self.monitored,
            pointing=self.pointing,
            variable=self.variable,
            extra=self.extra,
            properties=self.properties,
        )
