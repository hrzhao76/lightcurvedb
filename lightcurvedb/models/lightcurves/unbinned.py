"""Fields shared by unbinned lightcurves."""

from uuid import UUID

from pydantic import BaseModel, model_validator

from lightcurvedb.models.flags import FlagMask


class UnbinnedMeasurements(BaseModel):
    measurement_id: list[UUID] = []
    flags: list[FlagMask] = []
    flag_overrides: list[FlagMask] = []

    @model_validator(mode="after")
    def validate_mask_lengths(self) -> "UnbinnedMeasurements":
        count = len(self.measurement_id)
        if len(self.flags) != count or len(self.flag_overrides) != count:
            raise ValueError(
                "flags and flag_overrides must each match the length of measurement_id"
            )
        return self
