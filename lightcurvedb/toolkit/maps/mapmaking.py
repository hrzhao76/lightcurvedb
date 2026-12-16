"""Look up maps constructed from time-ordered observations."""

from lightcurvedb.client.sync import StorageClient
from lightcurvedb.models.mapcat import DepthOneMap


def maps_containing_obs(obs_id: str, catalog: StorageClient) -> list[DepthOneMap]:
    """Find all depth-one maps containing the observation identified by ``obs_id``.

    Parameters
    ----------
    obs_id : str
        SO observation ID of the TOD.
    catalog : StorageClient
        Client for the LightcurveDB backend to query.

    Returns
    -------
    list[DepthOneMap]
        Depth-one maps that include the observation.

    Raises
    ------
    CatalogNotFound
        If no TOD with this observation ID is found.
    """
    maps, _ = build_obslists([obs_id], catalog)
    return maps.get(obs_id, [])


def build_obslists(
    obs_ids: list[str], catalog: StorageClient
) -> tuple[dict[str, list[DepthOneMap]], list[str]]:
    """Collect the depth-one maps associated with each observation.

    Parameters
    ----------
    obs_ids : list[str]
        SO observation IDs to look up.
    catalog : StorageClient
        Client for the LightcurveDB backend to query.

    Returns
    -------
    dict[str, list[DepthOneMap]]
        Registered observations with associated maps, keyed by observation ID.
    list[str]
        Registered observations without associated maps, in input order.

    Raises
    ------
    CatalogNotFound
        If no TOD with a requested observation ID is found.
    """
    return catalog.call(catalog.backend.maps.maps_by_observations, obs_ids)
