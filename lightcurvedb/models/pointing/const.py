"""
Constant pointing model.
"""

from typing import Literal

from astropy.coordinates import SkyCoord

from .base import AngleInDegrees, PointingModelProtocol


class ConstantPointingModel(PointingModelProtocol):
    """Subtract a constant offset in right ascension and declination."""

    model_type: Literal["constant"] = "constant"

    ra_offset: AngleInDegrees
    dec_offset: AngleInDegrees

    def predict(self, pos: SkyCoord) -> SkyCoord:
        ra = pos.ra - self.ra_offset
        dec = pos.dec - self.dec_offset

        return SkyCoord(ra=ra, dec=dec, frame=pos.frame)
