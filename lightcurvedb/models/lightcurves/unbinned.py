"""Fields shared by unbinned lightcurves."""

from uuid import UUID

from pydantic import BaseModel, Field

from lightcurvedb.models.flags import PhotometryAssignment


class UnbinnedMeasurements(BaseModel):
    measurement_id: list[UUID] = []
    flags: list[int] = []
    flag_overrides: list[int] = []
    assignment: list[int] = Field(
        default_factory=lambda values: (
            [PhotometryAssignment.FORCED] * len(values["measurement_id"])
        )
    )
