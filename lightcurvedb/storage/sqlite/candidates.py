"""Candidate review operations against the local SQLite database."""

from datetime import UTC, datetime
from uuid import UUID

import astropy.units as u
from astropy.coordinates import SkyCoord
from pydantic import BaseModel

from lightcurvedb.models import (
    CandidateDecisionCommand,
    CandidateMerge,
    CandidateMergeCommand,
    CandidateReviewConflictError,
    CandidateReviewDecision,
    UnassignedSource,
    UnassignedSourceNotFoundException,
)
from lightcurvedb.models.flags import PhotometryAssignment
from lightcurvedb.models.review import decision_metadata
from lightcurvedb.storage.sqlite.catalog_schema import SOURCE_CATALOG
from lightcurvedb.storage.sqlite.connection import SQLiteConnection
from lightcurvedb.storage.sqlite.measurements import SQLiteUnassignedFluxStorage
from lightcurvedb.storage.sqlite.table import SQLiteTable


class SQLiteUnassignedSourceStorage(SQLiteTable):
    table = "sources"
    model = UnassignedSource
    not_found = UnassignedSourceNotFoundException
    json_columns = ("extra", "review_metadata")
    schema = SOURCE_CATALOG
    review_rows = """(SELECT source_id, ra, dec, first_seen, last_seen, status, version,
                             reviewed_by, reviewed_at, review_metadata, candidate_extra AS extra
                      FROM sources WHERE status IS NOT NULL)"""

    def __init__(
        self,
        connection: SQLiteConnection,
        fluxes: SQLiteUnassignedFluxStorage,
    ):
        super().__init__(connection)
        self.fluxes = fluxes

    def parameters(self, model: BaseModel) -> dict:
        values = super().parameters(model)
        values["candidate_extra"] = values.pop("extra")
        return values

    async def create(self, source: UnassignedSource) -> UUID:
        async with self.connection.transaction() as db:
            db.execute(
                """INSERT INTO sources (source_id, ra, dec, first_seen, last_seen, status, version,
                       reviewed_by, reviewed_at, review_metadata, candidate_extra, is_unassigned)
                   VALUES (:source_id, :ra, :dec, :first_seen, :last_seen, :status, :version,
                       :reviewed_by, :reviewed_at, :review_metadata, :candidate_extra, TRUE)""",
                self.parameters(source),
            )
        return source.source_id

    async def get(self, source_id: UUID) -> UnassignedSource:
        return await self.one(source_id=source_id, relation=self.review_rows)

    async def get_all(self, status=None) -> list[UnassignedSource]:
        if status is None:
            return await self.select(
                "ORDER BY last_seen DESC, source_id", relation=self.review_rows
            )
        return await self.select(
            "WHERE status = ? ORDER BY last_seen DESC, source_id",
            (status,),
            relation=self.review_rows,
        )

    async def get_in_radius(
        self, *, ra: float, dec: float, radius_arcmin: float, status=None
    ) -> list[UnassignedSource]:
        sources = await self.get_all(status=status)
        if not sources:
            return []
        positions = SkyCoord(
            [s.ra for s in sources], [s.dec for s in sources], unit=u.deg
        )
        distances = positions.separation(SkyCoord(ra, dec, unit=u.deg)).arcminute
        return [
            sources[i] for i in distances.argsort() if distances[i] <= radius_arcmin
        ]

    async def replace(self, source: UnassignedSource) -> None:
        async with self.connection.transaction():
            await self.get(source.source_id)
            self.update_row(source, "source_id")

    async def unmatched(
        self, source_id: UUID, version: int | None = None
    ) -> UnassignedSource:
        """Load the candidate under the review transaction's write lock."""
        try:
            source = await self.get(source_id)
        except UnassignedSourceNotFoundException as exc:
            raise CandidateReviewConflictError(
                "Unassigned source no longer exists"
            ) from exc
        if source.status != "unmatched":
            raise CandidateReviewConflictError("Only unmatched sources may be reviewed")
        if version is not None and version != source.version:
            raise CandidateReviewConflictError("Unassigned source review is stale")
        return source

    async def merge(self, command: CandidateMergeCommand) -> CandidateMerge:
        if command.source_id == command.target_source_id:
            raise CandidateReviewConflictError("A source cannot be merged into itself")
        async with self.connection.transaction():
            source = await self.unmatched(command.source_id, command.expected_version)
            target = await self.unmatched(command.target_source_id)
            await self.fluxes.move_to_source(
                source_id=source.source_id, target_source_id=target.source_id
            )

            source.status = "merged"
            source.reviewed_by = command.reviewer
            source.reviewed_at = datetime.now(UTC)
            source.review_metadata = {
                "target_source_id": str(target.source_id),
                "reason": command.reason,
            }
            source.version += 1
            target.first_seen = min(source.first_seen, target.first_seen)
            target.last_seen = max(source.last_seen, target.last_seen)
            target.version += 1
            self.update_row(source, "source_id")
            self.update_row(target, "source_id")
        return CandidateMerge(
            source_id=source.source_id, target_source_id=target.source_id
        )

    async def decide(
        self, command: CandidateDecisionCommand
    ) -> CandidateReviewDecision:
        async with self.connection.transaction() as db:
            source = await self.unmatched(command.source_id, command.expected_version)
            if command.outcome == "noise":
                assignment = PhotometryAssignment.NOISE
            else:
                assignment = PhotometryAssignment.ASSIGNED
                name = command.novel_name or command.external_evidence.identifier
                db.execute(
                    "UPDATE sources SET name = ?, is_unassigned = FALSE WHERE source_id = ?",
                    (name, str(source.source_id)),
                )

            for table in ("flux_measurements", "cutouts"):
                db.execute(
                    f"UPDATE {table} SET assignment = ? WHERE source_id = ? AND assignment = ?",
                    (
                        assignment,
                        str(source.source_id),
                        PhotometryAssignment.UNASSIGNED,
                    ),
                )

            source.status = command.outcome
            source.version += 1
            source.reviewed_by = command.reviewer
            source.reviewed_at = datetime.now(UTC)
            source.review_metadata = decision_metadata(command)
            self.update_row(source, "source_id")
        return CandidateReviewDecision(
            source_id=source.source_id, outcome=command.outcome
        )

    async def delete(self, source_id: UUID) -> None:
        async with self.connection.transaction() as db:
            row = db.execute(
                "SELECT is_unassigned FROM sources WHERE source_id = ? AND status IS NOT NULL",
                (str(source_id),),
            ).fetchone()
            if row is None:
                raise UnassignedSourceNotFoundException(
                    f"Candidate {source_id} not found"
                )

            if row["is_unassigned"]:
                db.execute("DELETE FROM sources WHERE source_id = ?", (str(source_id),))
            else:
                db.execute(
                    """UPDATE sources SET status = NULL, first_seen = NULL, last_seen = NULL,
                       version = NULL, reviewed_by = NULL, reviewed_at = NULL, review_metadata = NULL,
                       candidate_extra = NULL WHERE source_id = ?""",
                    (str(source_id),),
                )
