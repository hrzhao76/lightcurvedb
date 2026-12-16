"""
Extensions to core for sources.
"""

import asyncio
from math import cos, radians

from lightcurvedb.models.source import Source, SourceProperties
from lightcurvedb.storage.prototype.backend import Backend


async def source_read_all(backend: Backend) -> list[Source]:
    """
    Read all sources, with computed properties (e.g. median flux per module
    and frequency) merged into the stored catalog properties.
    """
    sources, median_flux_by_source = await asyncio.gather(
        backend.sources.get_all(),
        backend.analysis.get_median_flux_for_all_sources(),
    )

    for source in sources:
        per_module_frequency = median_flux_by_source.get(source.source_id)
        if per_module_frequency:
            properties = source.properties or SourceProperties()
            properties.median_flux = properties.median_flux | per_module_frequency
            source.properties = properties

    return sources


async def source_read_in_radius(
    center: tuple[float, float], radius: float, backend: Backend
) -> list[Source]:
    """
    Read sources in a bounding square of half-width `radius` degrees.

    The center is (RA, Dec) in degrees, in [-180, 180] and [-90, 90].
    Longitude half-width scales by 1/cos(Dec). A box touching either pole
    includes every longitude within its declination range.
    """
    ra, dec = center
    if not (-180 <= ra <= 180 and -90 <= dec <= 90):
        raise ValueError(f"Ra, dec out of bounds {ra}, {dec}")

    if not radius > 0:
        raise ValueError(
            f"Radius value {radius} unacceptable, must be strictly positive"
        )

    dec_min = max(-90.0, dec - radius)
    dec_max = min(90.0, dec + radius)
    if dec_min == -90 or dec_max == 90:
        ra_min, ra_max = -180.0, 180.0
    else:
        half_width = radius / cos(radians(dec))
        ra_min = (ra - half_width + 180) % 360 - 180
        ra_max = (ra + half_width + 180) % 360 - 180

    return await backend.sources.get_in_bounds(
        ra_min=ra_min, ra_max=ra_max, dec_min=dec_min, dec_max=dec_max
    )
