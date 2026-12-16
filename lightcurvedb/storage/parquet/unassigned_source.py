"""
Parquet implementation of unassigned source storage.
"""

import json
from asyncio import to_thread
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import UUID

import astropy.units as u
import pandas as pd
import pyarrow.compute as pc
from astropy.coordinates import SkyCoord

from lightcurvedb.models import (
    CandidateReviewConflictError,
    Source,
    UnassignedSource,
)
from lightcurvedb.models.exceptions import UnassignedSourceNotFoundException
from lightcurvedb.models.flags import PhotometryAssignment
from lightcurvedb.models.review import (
    CandidateDecisionCommand,
    CandidateMerge,
    CandidateMergeCommand,
    CandidateReviewDecision,
    decision_metadata,
)
from lightcurvedb.storage.parquet.cutout import PandasCutoutStorage
from lightcurvedb.storage.parquet.flux import PandasFluxMeasurementStorage
from lightcurvedb.storage.parquet.observations import (
    has_observations,
    move_pending,
    read_observations,
    write_observations,
)
from lightcurvedb.storage.parquet.source import StoredSource, source_row
from lightcurvedb.storage.parquet.table import read_frame, save_rows
from lightcurvedb.storage.prototype.unassigned_source import (
    ProvidesUnassignedSourceStorage,
)


def review_fields(source: UnassignedSource) -> dict:
    """Encode a candidate's shared position and review columns."""
    row = source.model_dump(mode="json", exclude={"source_id", "extra"})
    row.update(
        first_seen=source.first_seen,
        last_seen=source.last_seen,
        reviewed_at=source.reviewed_at,
        candidate_extra=source.extra.model_dump_json() if source.extra else None,
    )
    if row["review_metadata"] is not None:
        row["review_metadata"] = json.dumps(row["review_metadata"], allow_nan=False)
    return row


def candidates_from_frame(frame: pd.DataFrame) -> list[UnassignedSource]:
    """Read the indexed source identity and its review metadata."""
    candidates = []
    for source_id, row in frame.to_dict("index").items():
        row["extra"] = row["candidate_extra"]
        for field in ("extra", "review_metadata"):
            if row[field] is not None:
                row[field] = json.loads(row[field])
        candidates.append(
            UnassignedSource.model_validate(row | {"source_id": source_id})
        )
    return candidates


class PandasUnassignedSourceStorage(ProvidesUnassignedSourceStorage):
    """
    Parquet storage for sources awaiting cross-match review.
    """

    def __init__(
        self,
        path: Path,
        *,
        fluxes: PandasFluxMeasurementStorage,
        cutouts: PandasCutoutStorage,
    ):
        self.path = path
        self.observation_directories = (fluxes.base_path, cutouts.base_path)

    async def setup(self) -> None:
        """Candidate reviews use the file initialized by the source provider."""

    async def create(self, source: UnassignedSource) -> UUID:
        """
        Create an unassigned source and return its ID.
        """
        row = source_row(
            Source(source_id=source.source_id, name=None, ra=source.ra, dec=source.dec)
        )
        await save_rows(
            self.path, [row | review_fields(source) | {"is_unassigned": True}]
        )
        return source.source_id

    async def review_frame(self, source_id: UUID) -> pd.DataFrame:
        """Read a source with a candidate review, including after a decision."""
        frame = await read_frame(
            self.path,
            filters=(pc.field("source_id") == str(source_id))
            & pc.field("status").is_valid(),
        )
        if frame.empty:
            raise UnassignedSourceNotFoundException(
                f"Unassigned source {source_id} not found"
            )
        return frame

    async def get(self, source_id: UUID) -> UnassignedSource:
        """
        Retrieve an unassigned source by ID.
        """
        return candidates_from_frame(await self.review_frame(source_id))[0]

    async def replace(self, source: UnassignedSource) -> None:
        """Replace one source row in the Parquet file."""
        frame = await self.review_frame(source.source_id)
        row = frame.reset_index().to_dict("records")[0] | review_fields(source)
        await save_rows(self.path, [row], replace=True)

    async def unmatched(
        self, source_id: UUID, version: int | None = None
    ) -> UnassignedSource:
        """Load a candidate for review and check its expected version."""
        source = await self.get(source_id)
        if source.status != "unmatched":
            raise CandidateReviewConflictError("Only unmatched sources may be reviewed")
        if version is not None and source.version != version:
            raise CandidateReviewConflictError("Unassigned source review is stale")
        return source

    async def merge(self, command: CandidateMergeCommand) -> CandidateMerge:
        """Move the candidate's observations to the target and record the merge."""
        if command.source_id == command.target_source_id:
            raise CandidateReviewConflictError(
                "An unassigned source cannot be merged into itself"
            )

        source = await self.unmatched(command.source_id, command.expected_version)
        target = await self.unmatched(command.target_source_id)

        for directory in self.observation_directories:
            await move_pending(directory, source.source_id, target.source_id)

        source.status = "merged"
        source.version += 1
        source.reviewed_by = command.reviewer
        source.reviewed_at = datetime.now(UTC)
        source.review_metadata = {
            "target_source_id": str(target.source_id),
            "reason": command.reason,
        }
        await self.replace(source)

        target.first_seen = min(source.first_seen, target.first_seen)
        target.last_seen = max(source.last_seen, target.last_seen)
        target.version += 1
        await self.replace(target)

        return CandidateMerge(
            source_id=source.source_id,
            target_source_id=target.source_id,
        )

    async def decide(
        self, command: CandidateDecisionCommand
    ) -> CandidateReviewDecision:
        """Record the decision and assign accepted observations to a catalog source."""
        source = await self.unmatched(command.source_id, command.expected_version)
        frame = await self.review_frame(source.source_id)
        row = frame.reset_index().to_dict("records")[0]

        if command.outcome == "noise":
            assignment = PhotometryAssignment.NOISE
        else:
            assignment = PhotometryAssignment.ASSIGNED
            row["name"] = command.novel_name or command.external_evidence.identifier
            row["is_unassigned"] = False

        for directory in self.observation_directories:
            path = directory / f"{source.source_id}.parquet"
            rows = await to_thread(read_observations, path)
            pending = [
                item
                for item in rows
                if item["assignment"] == PhotometryAssignment.UNASSIGNED
            ]
            if pending:
                for item in pending:
                    item["assignment"] = assignment
                await to_thread(write_observations, path, rows)

        source.status = command.outcome
        source.version += 1
        source.reviewed_by = command.reviewer
        source.reviewed_at = datetime.now(UTC)
        source.review_metadata = decision_metadata(command)
        await save_rows(self.path, [row | review_fields(source)], replace=True)

        return CandidateReviewDecision(
            source_id=source.source_id, outcome=command.outcome
        )

    async def get_all(
        self,
        status: Literal["unmatched", "merged", "external_match", "novel", "noise"]
        | None = None,
    ) -> list[UnassignedSource]:
        """
        Retrieve all unassigned sources, optionally filtered by status.
        """
        state = pc.field("status")
        table = await read_frame(
            self.path, filters=state.is_valid() if status is None else state == status
        )
        return candidates_from_frame(table.sort_values("last_seen", ascending=False))

    async def get_in_radius(
        self,
        *,
        ra: float,
        dec: float,
        radius_arcmin: float,
        status: Literal["unmatched", "merged", "external_match", "novel", "noise"]
        | None = None,
    ) -> list[UnassignedSource]:
        """Filter the Parquet source table with great-circle separations."""
        centre = SkyCoord(ra=ra % 360.0 * u.deg, dec=dec * u.deg, frame="icrs")
        matches = []
        for source in await self.get_all(status=status):
            coordinate = SkyCoord(
                ra=source.ra % 360.0 * u.deg, dec=source.dec * u.deg, frame="icrs"
            )
            separation = float(centre.separation(coordinate).to_value(u.arcmin))
            if separation <= radius_arcmin:
                matches.append((separation, source))
        return [source for _, source in sorted(matches, key=lambda match: match[0])]

    async def delete(self, source_id: UUID) -> None:
        """
        Delete an unassigned source by ID.
        """
        table = await read_frame(self.path)
        key = str(source_id)
        if key not in table.index or pd.isna(table.at[key, "status"]):
            raise UnassignedSourceNotFoundException(
                f"Unassigned source {source_id} not found"
            )

        if table.at[key, "is_unassigned"]:
            for directory in self.observation_directories:
                if await has_observations(directory / f"{source_id}.parquet"):
                    raise CandidateReviewConflictError(
                        f"Candidate {source_id} still has observations"
                    )
            table = table.drop(key)
        else:
            for field in (
                StoredSource.model_fields.keys()
                - Source.model_fields.keys()
                - {"is_unassigned"}
            ):
                table.at[key, field] = None

        await to_thread(table.to_parquet, self.path)
