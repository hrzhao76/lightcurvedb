"""Asynchronous access to solar system ephemerides."""

from __future__ import annotations

from asyncio import to_thread
from typing import TYPE_CHECKING
from uuid import UUID

from astropy.coordinates import ICRS
from astropy.time import Time
from astropy.units import Quantity

from socat.database import RegisteredMovingSource, SolarSystemObject

if TYPE_CHECKING:
    from socat.client.db import Client


async def create_ephem(
    session: Client,
    sso_id: UUID,
    MPC_id: int | None,
    name: str,
    time: Time,
    position: ICRS,
    flux: Quantity | None = None,
) -> RegisteredMovingSource:
    """
    Create a new solar system ephemeris point in the database.

    Parameters
    ----------
    session : Client
        Catalog client used for this operation.
    sso_id : uuid.UUID
        Internal SO ID of source
    MPC_id : int | None
        MPC ID of source
    name : str
        Name of source
    time : Time
        Time of source ephem
    position : ICRS
        Position of source at time in ICRS coordinates
    flux : Quantity | None
        Flux of source at ephem point in mJy

    Returns
    -------
    RegisteredMovingSource
        Created ephem point
    """
    return await to_thread(
        session.create_ephem,
        sso_id=sso_id,
        MPC_id=MPC_id,
        name=name,
        time=time,
        position=position,
        flux=flux,
    )


async def get_ephem(ephem_id: UUID, session: Client) -> RegisteredMovingSource:
    """
    Get a solar system ephemeris point from the database.

    Parameters
    ----------
    ephem_id : uuid.UUID
        ID of solar system ephemeris point
    session : Client
        Catalog client used for this operation.

    Returns
    -------
    RegisteredMovingSource
        Requested ephemeris point

    Raises
    ------
    ValueError
        If the ephemeris point is not found.
    """
    return await to_thread(session.get_ephem, ephem_id=ephem_id)


async def get_ephem_points(
    source: SolarSystemObject, t_min: Time, t_max: Time, session: Client
) -> list[RegisteredMovingSource]:
    """
    Get all solar system ephemeris points for a given source within a time range.

    Parameters
    ----------
    source : SolarSystemObject
        Source for which to get ephemeris points
    t_min : Time
        Minimum time of ephemeris points to retrieve
    t_max : Time
        Maximum time of ephemeris points to retrieve
    session : Client
        Catalog client used for this operation.

    Returns
    -------
    list[RegisteredMovingSource]
        List of requested ephemeris points
    """
    return await to_thread(
        session.get_ephem_points, sso_id=source.sso_id, t_min=t_min, t_max=t_max
    )


async def get_ephem_by_sso_id(
    sso_id: UUID, session: Client
) -> list[RegisteredMovingSource]:
    """
    Get all solar system ephemeris points for a given source.

    Parameters
    ----------
    sso_id : uuid.UUID
        Internal ID of source for which to get ephemeris points
    session : Client
        Catalog client used for this operation.

    Returns
    -------
    list[RegisteredMovingSource]
        List of requested ephemeris points
    """
    return await to_thread(session.get_ephem_by_sso_id, sso_id=sso_id)


async def update_ephem(
    ephem_id: UUID,
    session: Client,
    sso_id: UUID | None,
    MPC_id: int | None,
    name: str | None,
    time: Time | None,
    position: ICRS | None,
    flux: Quantity | None = None,
) -> RegisteredMovingSource:
    """
    Update an existing solar system ephemeris point.

    Parameters
    ----------
    ephem_id : uuid.UUID
        ID of ephem.
    session : Client
        Catalog client used for this operation.
    sso_id : uuid.UUID | None
        Internal SO ID of source
    MPC_id : int | None
        MPC ID of source
    name : str | None
        Name of source
    time : Time | None
        Time of source ephem
    position : ICRS | None
        Position of source in ICRS coordinates
    flux : Quantity | None
        Flux of source at ephem point in mJy

    Returns
    -------
    RegisteredMovingSource
        Updated ephemeris point.

    Raises
    ------
    ValueError
        If the ephemeris point is not found.
    """
    return await to_thread(
        session.update_ephem,
        ephem_id=ephem_id,
        sso_id=sso_id,
        MPC_id=MPC_id,
        name=name,
        time=time,
        position=position,
        flux=flux,
    )


async def delete_ephem(ephem_id: UUID, session: Client) -> None:
    """
    Delete a solar system ephemeris point from the database.

    Parameters
    ----------
    ephem_id : uuid.UUID
        ID of ephemeris point to delete
    session : Client
        Catalog client used for this operation.

    Returns
    -------
    None

    Raises
    ------
    ValueError
        If the ephem point is not found.
    """
    await to_thread(session.delete_ephem, ephem_id=ephem_id, missing_ok=False)
