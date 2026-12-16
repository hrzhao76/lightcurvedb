"""
Source information
"""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic import Field as PydanticField
from uuid_extensions import uuid7


class CrossMatch(BaseModel):
    """
    A cross match between this source and another one.
    """

    model_config = ConfigDict(extra="allow")
    name: str


class SourceMetadata(BaseModel):
    """
    Additional metadata about sources stored as a JSONB
    column.
    """

    model_config = ConfigDict(extra="allow")
    cross_matches: list[CrossMatch] = PydanticField(default_factory=list)
    socat_id: UUID | None = None


class SourceProperties(BaseModel):
    """
    Additional properties about sources stored as a JSONB
    column.
    """

    # Keyed as f"{module}_{frequency}", e.g. "i1_90".
    model_config = ConfigDict(extra="allow")
    median_flux: dict[str, float] = Field(default_factory=dict)


def signed_ra(ra: float) -> float:
    """Convert signed or unsigned ICRS right ascension to [-180, 180) degrees."""
    if not -180 <= ra <= 360:
        raise ValueError("Right ascension must be in [-180, 180] or [0, 360] degrees")
    return ra - 360 if ra >= 180 else ra


class Source(BaseModel):
    """
    Source identity shared by the fixed catalog and its observations.

    `source_id` is the SO identifier. `socat_id` is an optional external
    catalog alias. For fixed sources, `ra` and `dec` give the ICRS position
    in degrees. Right ascension is normalized to [-180, 180) and declination
    lies in [-90, 90]. `flux_mjy` is the optional catalog flux density in mJy.
    `monitored` marks a target for monitoring and `pointing` marks a
    pointing calibrator. Both flags default to false.
    """

    source_id: UUID = Field(default_factory=uuid7)
    socat_id: UUID | None = None
    name: str | None = "No Name"
    ra: float | None
    dec: float | None = Field(ge=-90, le=90)
    flux_mjy: float | None = None
    monitored: bool = False
    pointing: bool = False
    variable: bool = False
    extra: SourceMetadata | None = None
    properties: SourceProperties | None = None

    @field_validator("ra")
    @classmethod
    def normalize_ra(cls, value: float | None) -> float | None:
        return signed_ra(value) if value is not None else None
