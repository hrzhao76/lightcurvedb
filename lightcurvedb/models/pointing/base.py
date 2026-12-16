"""
Base pointing model.
"""

from abc import ABC, abstractmethod
from typing import Annotated, Literal

from astropy import units as u
from astropy.coordinates import SkyCoord
from pydantic import BaseModel, PlainSerializer, PlainValidator


def angle_in_degrees(value) -> u.Quantity:
    """Normalize a pointing offset or its stored value/unit pair to degrees."""
    if isinstance(value, dict):
        if "value" not in value or "unit" not in value:
            raise ValueError(
                "A pointing offset requires both a value and an angular unit"
            )
        return u.Quantity(value["value"], value["unit"]).to(u.deg)
    return u.Quantity(value).to(u.deg)


AngleInDegrees = Annotated[
    u.Quantity,
    PlainValidator(angle_in_degrees, json_schema_input_type=dict | str),
    PlainSerializer(
        lambda angle: {"value": angle.value.tolist(), "unit": "deg"},
        return_type=dict,
        when_used="json",
    ),
]


class PointingModelStats(BaseModel):
    """Mean and standard deviation of RA/Dec offsets, and number of fitted sources."""

    mean_ra_offset: AngleInDegrees | None = None
    mean_dec_offset: AngleInDegrees | None = None
    stddev_ra_offset: AngleInDegrees | None = None
    stddev_dec_offset: AngleInDegrees | None = None
    n_sources: int | None = None


class PointingModelProtocol(ABC, BaseModel):
    model_type: Literal["protocol"] = "protocol"

    @abstractmethod
    def predict(self, pos: SkyCoord) -> SkyCoord:
        """
        Use the pointing model to predict the underlying sky coordinate
        from the one initially predicted in the map.
        """
        ...
