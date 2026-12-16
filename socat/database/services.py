"""Registered astroquery services."""

import json
from typing import Any
from uuid import UUID

from pydantic import BaseModel


class AstroqueryService(BaseModel):
    """An Astroquery service available to catalog clients.

    Attributes
    ----------
    service_id : UUID
        Unique service identifier.
    name : str
        Name of the service.
    config : dict[str, Any]
        JSON configuration options for queries to the service.
    """

    service_id: UUID
    name: str
    config: dict[str, Any]

    @classmethod
    def from_row(cls, row: dict):
        values = dict(row)
        if isinstance(values["config"], str):
            values["config"] = json.loads(values["config"])
        return cls(**values)
