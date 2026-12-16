"""Asynchronous queries spanning fixed and moving sources."""

from __future__ import annotations

from asyncio import to_thread
from typing import TYPE_CHECKING

from astropy.coordinates import ICRS
from astropy.time import Time

from .generator import SourceGenerator

if TYPE_CHECKING:
    from socat.client.db import Client


async def get_box(
    lower_left: ICRS, upper_right: ICRS, t_min: Time, t_max: Time, session: Client
) -> list[SourceGenerator]:
    """
    Get a list of all sources within a box between given time bounds.
    """
    return await to_thread(
        session.get_box,
        lower_left=lower_left,
        upper_right=upper_right,
        t_min=t_min,
        t_max=t_max,
    )


async def get_monitored_sources(
    t_min: Time, t_max: Time, session: Client
) -> list[SourceGenerator]:
    """
    Get a list of all monitored sources (both fixed and moving) between given time bounds.

    Parameters
    ----------
    t_min : Time
        Start of time range.
    t_max : Time
        End of time range.
    session : Client
        Catalog client used for this operation.

    Returns
    -------
    list[SourceGenerator]
        List of SourceGenerators for all monitored sources.
    """
    return await to_thread(session.get_monitored_sources, t_min=t_min, t_max=t_max)


async def get_pointing_sources(
    t_min: Time, t_max: Time, session: Client
) -> list[SourceGenerator]:
    """
    Get a list of all pointing sources (both fixed and moving) between given time bounds.

    Parameters
    ----------
    t_min : Time
        Start of time range.
    t_max : Time
        End of time range.
    session : Client
        Catalog client used for this operation.

    Returns
    -------
    list[SourceGenerator]
        List of SourceGenerators for all pointing sources.
    """
    return await to_thread(session.get_pointing_sources, t_min=t_min, t_max=t_max)
