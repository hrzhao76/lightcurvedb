"""Quality masks and source assignment for measurements and cutouts."""

from enum import IntEnum

from pydantic import BaseModel, Field


class PhotometryAssignment(IntEnum):
    """Assignment of an individual flux measurement or cutout.

    FORCED is forced photometry on a catalog source. UNASSIGNED is a detection
    awaiting review. ASSIGNED is a detection accepted into the catalog. NOISE
    is a detection classified as noise. DETACHED is accepted photometry whose
    candidate history was explicitly removed.
    """

    FORCED = 0
    UNASSIGNED = 1
    ASSIGNED = 2
    NOISE = 3
    DETACHED = 4


CATALOG_ASSIGNMENTS = (
    PhotometryAssignment.FORCED,
    PhotometryAssignment.ASSIGNED,
    PhotometryAssignment.DETACHED,
)
REVIEW_ASSIGNMENTS = (
    PhotometryAssignment.UNASSIGNED,
    PhotometryAssignment.ASSIGNED,
    PhotometryAssignment.NOISE,
)


class MeasurementFlags(BaseModel):
    flags: int = Field(default=0, description="Recorded quality flag bits.")
    flag_overrides: int = Field(
        default=0, description="Bits that suppress the corresponding quality flags."
    )
    assignment: int = PhotometryAssignment.FORCED

    @property
    def flagged(self) -> bool:
        """Whether at least one recorded flag has no matching override."""
        return bool(self.flags & ~self.flag_overrides)
