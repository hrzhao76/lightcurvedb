"""Parquet storage for catalog and candidate cutouts."""

from pathlib import Path
from typing import Literal
from uuid import UUID

from asyncer import asyncify

from lightcurvedb.models import Cutout
from lightcurvedb.models.exceptions import CutoutNotFoundException
from lightcurvedb.storage.parquet.observations import (
    append_observations,
    measurement_files,
    select_observations,
    write_observations,
)
from lightcurvedb.storage.prototype.cutout import ProvidesCutoutStorage


class PandasCutoutStorage(ProvidesCutoutStorage):
    def __init__(self, path: Path):
        self.base_path = path.with_suffix("") if path.suffix == ".parquet" else path

    async def setup(self) -> None:
        self.base_path.mkdir(parents=True, exist_ok=True)

    async def create(self, cutout: Cutout) -> UUID:
        """Store one cutout."""
        await self.create_batch([cutout])
        return cutout.measurement_id

    async def create_batch(
        self,
        cutouts: list[Cutout],
        bulk_insert_mode: Literal["text", "json", "csv", "rowwise"] | None = None,
    ) -> None:
        """Store a batch of cutouts."""
        await append_observations(self.base_path, cutouts)

    @asyncify
    def retrieve_cutouts_for_source(
        self, source_id: UUID, *, unassigned: bool = False
    ) -> list[Cutout]:
        """Retrieve cutouts for a catalog source or a candidate's review history."""
        rows = select_observations(
            self.base_path, source_id=source_id, unassigned=unassigned
        )
        return [Cutout.model_validate(row) for row in rows]

    @asyncify
    def retrieve_cutout(
        self, source_id: UUID, measurement_id: UUID, *, unassigned: bool = False
    ) -> Cutout:
        """Retrieve one cutout from a source's catalog or candidate view."""
        rows = select_observations(
            self.base_path,
            source_id=source_id,
            measurement_id=measurement_id,
            unassigned=unassigned,
        )
        if not rows:
            raise CutoutNotFoundException(
                f"Cutout with measurement ID {measurement_id} not found"
            )
        return Cutout.model_validate(rows[0])

    @asyncify
    def delete(self, measurement_id: UUID) -> None:
        """Delete a cutout by ID."""
        key = str(measurement_id)
        for path, rows, _ in measurement_files(self.base_path, key):
            write_observations(
                path, [row for row in rows if row["measurement_id"] != key]
            )
