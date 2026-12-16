"""Asynchronous access to solar system objects."""

from __future__ import annotations

from asyncio import to_thread
from typing import TYPE_CHECKING
from uuid import UUID

from astropy.coordinates import ICRS
from astropy.time import Time

from socat.database import SolarSystemObject

if TYPE_CHECKING:
    from socat.client.db import Client


async def create_sso(
    name: str, MPC_id: int | None, session: Client, *, flags: dict | None = None
) -> SolarSystemObject:
    """
    Create a new solar system source in the database.

    Parameters
    ----------
    name : str
        Name of solar system source
    MPC_id : int | None
        Minor Planet Center ID of source
    session : Client
        Catalog client used for this operation.
    flags : dict | None
        Monitoring and pointing-calibration flags for the object.
    """
    return await to_thread(session.create_sso, name=name, MPC_id=MPC_id, flags=flags)


async def get_sso(sso_id: UUID, session: Client) -> SolarSystemObject:
    """
    Get a solar system source from the database by id.

    Parameters
    ----------
    sso_id : UUID
        ID of source
    session : Client
        Catalog client used for this operation.

    Returns
    -------
    SolarSystemObject
        Requested solar system source

    Raises
    ------
    ValueError
        If the source is not found.
    """
    return await to_thread(session.get_sso, sso_id=sso_id)


async def get_box_sso(
    lower_left: ICRS, upper_right: ICRS, t_min: Time, t_max: Time, session: Client
) -> list[SolarSystemObject]:
    """Find solar system objects with at least one ephemeris point inside the
    sky box between t_min and t_max, inclusive.

    Parameters
    ----------
    lower_left : ICRS
        Lower left corner of box
    upper_right : ICRS
        Upper right corner of box
    t_min : Time
        Start time of box
    t_max : Time
        End time of box
    session : Client
        Catalog client used for this operation.

    Returns
    -------
    list[SolarSystemObject]
        Solar system objects matching the sky and time bounds.
    """
    return await to_thread(
        session.get_box_sso,
        lower_left=lower_left,
        upper_right=upper_right,
        t_min=t_min,
        t_max=t_max,
    )


async def get_sso_name(sso_name: str, session: Client) -> list[SolarSystemObject]:
    """
    Get a solar system source by name.

    Parameters
    ----------
    sso_name : str
        Name of source
    session : Client
        Catalog client used for this operation.

    Returns
    -------
    source_list : list[SolarSystemObject]
        Requested solar system sources

    Raises
    ------
    ValueError
        If the source is not found.
    """
    return await to_thread(session.get_sso_name, name=sso_name)


async def get_sso_MPC_id(MPC_id: int, session: Client) -> list[SolarSystemObject]:
    """
    Get a solar system source by MPC ID.

    Parameters
    ----------
    MPC_id : int
        Minor Planet Center ID of source
    session : Client
        Catalog client used for this operation.

    Returns
    -------
    source_list : list[SolarSystemObject]
        Requested solar system sources

    Raises
    ------
    ValueError
        If the source is not found.
    """
    return await to_thread(session.get_sso_MPC_id, MPC_id=MPC_id)


async def update_sso(
    sso_id: UUID, name: str | None, MPC_id: int | None, session: Client
) -> SolarSystemObject:
    """
    Update a solar system source.

    Parameters
    ----------
    sso_id : uuid.UUID
        Internal SO source ID
    name : str
        Name of solar system source
    MPC_id : int | None
        Minor Planet Center ID of source
    session : Client
        Catalog client used for this operation.

    Returns
    -------
    SolarSystemObject
        Modified solar system source

    Raises
    ------
    ValueError
        If the source is not found.
    """
    return await to_thread(session.update_sso, sso_id=sso_id, name=name, MPC_id=MPC_id)


async def delete_sso(sso_id: UUID, session: Client) -> None:
    """
    Delete a solar system source from the database.

    Parameters
    ----------
    sso_id : uuid.UUID
        ID of source
    session : Client
        Catalog client used for this operation.

    Returns
    -------
    None

    Raises
    ------
    ValueError
        If the source is not found.
    """
    await to_thread(session.delete_sso, sso_id=sso_id, missing_ok=False)
