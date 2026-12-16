import logging
import warnings
from copy import copy
from importlib import import_module
from typing import Literal

import numpy as np
from astropy.coordinates import ICRS
from astropy.units import Quantity
from astroquery.simbad import conf as simbad_conf
from asyncer import asyncify
from pydantic import BaseModel
from pyvo.dal.exceptions import DALServiceError
from requests.exceptions import ConnectionError, HTTPError, Timeout

from .database import AstroqueryService


def query_service(
    name: str, method: Literal["query_object", "query_region"], *args, **kwargs
):
    """Query an astroquery service, trying SIMBAD mirrors on service outages.

    Raises
    ------
    DALServiceError
        The TAP service could not fulfill the request.
    ConnectionError
        The available servers could not be reached.
    Timeout
        The final server timed out.
    HTTPError
        The final server returned an unsuccessful HTTP status.
    """
    service = getattr(import_module(f"astroquery.{name.lower()}"), name)
    if name != "Simbad":
        return getattr(service, method)(*args, **kwargs)

    preferred = service.server
    mirrors = iter(server for server in simbad_conf.servers_list if server != preferred)
    while True:
        try:
            return getattr(service, method)(*args, **kwargs)
        except (DALServiceError, ConnectionError, Timeout, HTTPError) as error:
            status = None
            if isinstance(error, DALServiceError):
                status = error.code
            elif isinstance(error, HTTPError) and error.response is not None:
                status = error.response.status_code
            if status and status < 500 and status not in (404, 408):
                raise
            mirror = next(mirrors, None)
            if mirror is None:
                raise
            logging.getLogger(__name__).warning(
                "SIMBAD server %s unavailable, retrying on %s", service.server, mirror
            )
            # The shared astroquery client may be serving other requests.
            service = copy(service)
            service.server = mirror


class AstroqueryReturn(BaseModel):
    """
    Pydantic Model which contains information about a source returned by astroquery.

    Attributes
    ----------
    name : str
        Name of the source
    ra : float
        ICRS right ascension in degrees.
    dec : float
        ICRS declination in degrees.
    flux : float | None
        Optional flux density in mJy.
    provider : str
        Service which resolved this source
    distance : float
        Angular separation from the query center in degrees.
    """

    name: str
    ra: float
    dec: float
    flux: float | None
    provider: str
    distance: float


async def get_source_info(
    name: str,
    astroquery_service: str,
    requested_params: list[str] | None = None,
    config: dict | None = None,
) -> dict:
    """
    Get source info by name using astroquery

    Parameters
    ----------
    name : str
        Name of source to resolve
    astroquery_service : str
        Name of astroquery service to use to resolve name
    requested_params : list[str] | None
        Service table columns to retrieve. Defaults to `ra` and `dec`.
    config : dict | None
        Registered column mappings, such as `ra_col`, `dec_col` and `flux_col`.

    Returns
    -------
    source_info : dict
        Values from the first match, keyed by requested column. Missing
        results or columns have a value of None. Coordinates are in degrees,
        with signed right ascension, and the standard flux column is in mJy.
    """

    if requested_params is None:
        requested_params = ["ra", "dec"]

    result_table = await asyncify(query_service)(
        astroquery_service, "query_object", name
    )
    result_dict = {param: None for param in requested_params}
    if result_table is None or not len(result_table):
        return result_dict
    if len(result_table) > 1:
        warnings.warn("More than one source resolved, returning first")
    config = config or {}
    units = {"ra": "deg", "dec": "deg", "flux": "mJy"}
    for param in requested_params:
        column = config.get(f"{param}_col", param)
        if column not in result_table.colnames or np.ma.is_masked(
            result_table[column][0]
        ):
            continue
        value = result_table[column][0]
        if param in units:
            value = Quantity(result_table[column])[0].to_value(units[param])
        result_dict[param] = value - 360 if param == "ra" and value > 180 else value

    return result_dict


async def cone_search(
    position: ICRS,
    service_list: list[AstroqueryService],
    radius: Quantity,
) -> list[AstroqueryReturn]:
    """
    Search the supplied Astroquery services for sources inside a circular sky region.

    Parameters
    ----------
    position : ICRS
        Position of center of cone
    radius : Quantity
        Radius of cone search
    service_list : list[AstroqueryService]
        Services to query and their source-table column mappings.

    Returns
    -------
    source_list : list[AstroqueryReturn]
        List of AstroqueryReturn objects specifying name, ra, dec, provider, and distance from center of source
    """

    source_list = []

    for service in service_list:
        result_table = await asyncify(query_service)(
            service.name, "query_region", position, radius=radius
        )
        if result_table is None or not len(result_table):
            continue
        ra_col = service.config["ra_col"]
        dec_col = service.config["dec_col"]
        positions = ICRS(
            ra=Quantity(result_table[ra_col]), dec=Quantity(result_table[dec_col])
        )
        distances = position.separation(positions).deg
        flux_col = service.config.get("flux_col")
        flux = Quantity(result_table[flux_col]).to_value("mJy") if flux_col else None
        for i, row in enumerate(result_table):
            if np.ma.is_masked(row[ra_col]) or np.ma.is_masked(row[dec_col]):
                continue
            source_list.append(
                AstroqueryReturn(
                    name=row[service.config["name_col"]],
                    ra=positions.ra.deg[i],
                    dec=positions.dec.deg[i],
                    flux=flux[i]
                    if flux is not None and not np.ma.is_masked(row[flux_col])
                    else None,
                    provider=service.name,
                    distance=distances[i],
                )
            )

    return source_list
