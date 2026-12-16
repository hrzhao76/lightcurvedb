"""Sky coverage queries for the map catalog."""

from typing import overload

from astropy.coordinates import ICRS

from lightcurvedb.client.sync import StorageClient
from lightcurvedb.models.mapcat import DepthOneMap


@overload
def get_maps_by_coverage(
    position: ICRS, catalog: StorageClient
) -> list[DepthOneMap]: ...


@overload
def get_maps_by_coverage(
    position: list[ICRS], catalog: StorageClient
) -> list[list[DepthOneMap]]: ...


def get_maps_by_coverage(
    position: list[ICRS] | ICRS, catalog: StorageClient
) -> list[list[DepthOneMap]] | list[DepthOneMap]:
    """Find the depth-one maps covering one ICRS position or each position in a list.

    Parameters
    ----------
    position : ICRS or list[ICRS]
        Sky position or positions to query for coverage, in ICRS coordinates.
    catalog : StorageClient
        Client for the LightcurveDB backend to query.

    Returns
    -------
    list[DepthOneMap] or list[list[DepthOneMap]]
        Maps covering a single position, or one list per position in input order.

    Raises
    ------
    ValueError
        If RA or Dec is nonfinite or Dec is outside [-90, 90] degrees.
    """
    return catalog.call(catalog.backend.maps.maps_by_coverage, position)
