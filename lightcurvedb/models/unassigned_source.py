"""
Unassigned source information.
"""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel
from pydantic import Field as PydanticField


class UnassignedSourceMetadata(BaseModel):
    """
    Additional metadata about unassigned sources stored as a JSONB column.
    """

    flags: list[str] = PydanticField(default=[])
    simulation_scenario: str | None = None
    reference_name: str | None = None
    simulation_seed: int | None = None


class UnassignedSource(BaseModel):
    """
    The review record for a source, including its history after a decision.
    """

    source_id: UUID
    ra: float
    dec: float
    first_seen: datetime
    last_seen: datetime
    status: Literal["unmatched", "merged", "external_match", "novel", "noise"] = (
        "unmatched"
    )
    version: int = 1
    reviewed_by: str | None = None
    reviewed_at: datetime | None = None
    review_metadata: dict[str, Any] | None = None
    extra: UnassignedSourceMetadata | None = None
