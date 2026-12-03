"""Quality masks for individual measurements and cutouts."""

from typing import Annotated

from pydantic import BaseModel, Field

FlagMask = Annotated[int, Field(strict=True, ge=0, le=0xFFFFFFFF)]


class MeasurementFlags(BaseModel):
    flags: FlagMask = Field(default=0, description="Recorded quality flag bits.")
    flag_overrides: FlagMask = Field(
        default=0, description="Bits that suppress the corresponding quality flags."
    )

    @property
    def flagged(self) -> bool:
        """Whether at least one recorded flag has no matching override."""
        return bool(self.flags & ~self.flag_overrides)
