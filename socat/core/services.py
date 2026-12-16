"""Asynchronous access to registered astroquery services."""

from __future__ import annotations

from asyncio import to_thread
from typing import TYPE_CHECKING, Any
from uuid import UUID

from socat.database import AstroqueryService

if TYPE_CHECKING:
    from socat.client.db import Client


async def create_service(
    name: str, config: dict[str, Any], session: Client
) -> AstroqueryService:
    """
    Create a new astroquery service in the database.

    Parameters
    ----------
    name : str
        Name of service
    session : Client
        Catalog client used for this operation.
    config : dict[str, Any]
        JSON that supplies the query configuration
    """
    return await to_thread(session.create_service, name=name, config=config)


async def get_service(service_id: UUID, session: Client) -> AstroqueryService:
    """
    Get an astroquery service from the database by id.

    Parameters
    ----------
    service_id : uuid.UUID
        ID of service
    session : Client
        Catalog client used for this operation.

    Returns
    -------
    AstroqueryService
        Requested astroquery service

    Raises
    ------
    ValueError
        If the service is not found.
    """
    return await to_thread(session.get_service, service_id=service_id)


async def get_all_services(session: Client) -> list[AstroqueryService]:
    """
    Return all astroquery services.

    Parameters
    ----------
    session : Client
        Catalog client used for this operation.

    Returns
    -------
    list[AstroqueryService]
        List of all available astroquery services
    """
    return await to_thread(session.get_all_services)


async def get_service_name(
    service_name: str, session: Client
) -> list[AstroqueryService]:
    """
    Get an astroquery service from the database by name.

    Parameters
    ----------
    service_name : str
        Name of service
    session : Client
        Catalog client used for this operation.

    Returns
    -------
    service_list : list[AstroqueryService]
        Requested astroquery services

    Raises
    ------
    ValueError
        If the service is not found.
    """
    return await to_thread(session.get_service_name, name=service_name)


async def update_service(
    service_id: UUID, name: str | None, config: dict[str, Any] | None, session: Client
) -> AstroqueryService:
    """
    Update an astroquery service in the database.

    Parameters
    ----------
    service_id : UUID
        ID of service
    name : str | None
        Name of service
    config : dict[str, Any] | None
        JSON that supplies the query configuration
    session : Client
        Catalog client used for this operation.

    Returns
    -------
    AstroqueryService
        Updated Astroquery service.

    Raises
    ------
    ValueError
        If the service is not found or no changes are supplied.
    """
    return await to_thread(
        session.update_service, service_id=service_id, name=name, config=config
    )


async def delete_service(service_id: UUID, session: Client) -> None:
    """
    Delete a service from the database.

    Parameters
    ----------
    service_id : uuid.UUID
        ID of service
    session : Client
        Catalog client used for this operation.

    Returns
    -------
    None

    Raises
    ------
    ValueError
        If the service is not found.
    """
    await to_thread(session.delete_service, service_id=service_id, missing_ok=False)
