"""Asynchronous access to fixed sources."""

from __future__ import annotations

from asyncio import to_thread
from typing import TYPE_CHECKING
from uuid import UUID

from astropy.coordinates import ICRS
from astropy.units import Quantity

from socat.database import RegisteredFixedSource

if TYPE_CHECKING:
    from socat.client.db import Client


async def create_source(
    position: ICRS,
    session: Client,
    name: str | None = None,
    flux: Quantity | None = None,
    flags: dict | None = None,
    *,
    source_id: UUID | None = None,
    variable: bool = False,
    extra: dict | None = None,
    properties: dict | None = None,
) -> RegisteredFixedSource:
    """
    Create a new source in the database.

    Parameters
    ----------
    position : ICRS
        ICRS position of source
    flux : Quantity | None
        Flux of source. Optional.
    name : str | None
        Name of source. Optional.
    session : Client
        Catalog client used for this operation.
    flags : dict | None
        Dictionary of flag values. Accepted keys: 'monitored' (bool),
        'pointing' (bool). Optional.
    source_id : UUID, optional
        Existing SO identifier to retain when importing a source.
    variable : bool, optional
        Whether the source is variable.
    extra : dict, optional
        Additional source metadata.
    properties : dict, optional
        Stored source properties.

    Returns
    -------
    RegisteredFixedSource
        Source that has been created
    """
    return await to_thread(
        session.create_source,
        position=position,
        name=name,
        flux=flux,
        flags=flags,
        source_id=source_id,
        variable=variable,
        extra=extra,
        properties=properties,
    )


async def get_source(source_id: UUID, session: Client) -> RegisteredFixedSource:
    """
    Get a source from the database.

    Parameters
    ----------
    source_id : uuid.UUID
        ID of source of interest
    session : Client
        Catalog client used for this operation.

    Returns
    -------
    RegisteredFixedSource
        Source matching the requested identifier.

    Raises
    ------
    ValueError
        If the source is not found.
    """
    return await to_thread(session.get_source, source_id=source_id)


async def get_box_fixed(
    lower_left: ICRS, upper_right: ICRS, session: Client
) -> list[RegisteredFixedSource]:
    """
    Get all sources in a box bounded by ra_min, ra_max, dec_min, dec_max.

    Parameters
    ----------
    lower_left : ICRS
        Lower left bound of box
    upper_right : ICRS
        Upper right bound of box
    session : Client
        Catalog client used for this operation.

    Returns
    -------
    list[RegisteredFixedSource]
        List of sources in box
    """
    return await to_thread(
        session.get_box_fixed, lower_left=lower_left, upper_right=upper_right
    )


async def update_source(
    source_id: UUID,
    position: ICRS | None,
    session: Client,
    flux: Quantity | None = None,
    name: str | None = None,
    *,
    flags: dict | None = None,
    variable: bool | None = None,
    extra: dict | None = None,
    properties: dict | None = None,
) -> RegisteredFixedSource:
    """
    Update a source in the database.

    Parameters
    ----------
    source_id : uuid.UUID
        ID of source to update
    position : ICRS | None
        Position of source in ICRS coordinates
    flux : Quantity | None
        Flux of source. Optional.
    session : Client
        Catalog client used for this operation.
    name : str | None
        Name of source
    flags : dict | None
        Monitoring and pointing-calibration flags to update.
    variable : bool, optional
        Whether the source is variable.
    extra : dict, optional
        Additional source metadata.
    properties : dict, optional
        Stored source properties.

    Returns
    -------
    RegisteredFixedSource
        Source that has been updated

    Raises
    ------
    ValueError
        If the source is not found.
    """
    return await to_thread(
        session.update_source,
        source_id=source_id,
        position=position,
        flux=flux,
        name=name,
        flags=flags,
        variable=variable,
        extra=extra,
        properties=properties,
    )


async def delete_source(source_id: UUID, session: Client) -> None:
    """
    Delete a source from the database.

    Parameters
    ----------
    source_id : uuid.UUID
        ID of source to delete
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
    await to_thread(session.delete_source, source_id=source_id, missing_ok=False)
