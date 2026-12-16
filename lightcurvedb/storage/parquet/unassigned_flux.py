"""Candidate review views of the ordinary flux partitions."""

from uuid import UUID

from asyncer import asyncify

from lightcurvedb.models import UnassignedFluxMeasurement
from lightcurvedb.models.exceptions import (
    CatalogConflict,
    UnassignedFluxMeasurementNotFoundException,
)
from lightcurvedb.models.flags import REVIEW_ASSIGNMENTS, PhotometryAssignment
from lightcurvedb.storage.parquet.cutout import PandasCutoutStorage
from lightcurvedb.storage.parquet.flux import PandasFluxMeasurementStorage
from lightcurvedb.storage.parquet.observations import (
    measurement_files,
    move_pending,
    read_observations,
    select_observations,
    write_observations,
)
from lightcurvedb.storage.prototype.unassigned_flux import (
    ProvidesUnassignedFluxMeasurementStorage,
)


class PandasUnassignedFluxMeasurementStorage(ProvidesUnassignedFluxMeasurementStorage):
    def __init__(
        self, fluxes: PandasFluxMeasurementStorage, cutouts: PandasCutoutStorage
    ):
        self.fluxes = fluxes
        self.cutouts = cutouts

    async def setup(self) -> None:
        """Use the ordinary flux partitions."""
        await self.fluxes.setup()

    async def create(self, measurement: UnassignedFluxMeasurement) -> UUID:
        """Store a candidate measurement in the flux partitions."""
        return await self.fluxes.create(measurement)

    @asyncify
    def get(self, measurement_id: UUID) -> UnassignedFluxMeasurement:
        """Retrieve a candidate measurement, including its history after review."""
        rows = select_observations(
            self.fluxes.base_path, measurement_id=measurement_id, unassigned=True
        )
        if not rows:
            raise UnassignedFluxMeasurementNotFoundException(
                f"Unassigned flux measurement {measurement_id} not found"
            )
        return UnassignedFluxMeasurement.model_validate(rows[0])

    @asyncify
    def get_for_source(self, source_id: UUID) -> list[UnassignedFluxMeasurement]:
        """Retrieve a candidate's measurements in observation order."""
        rows = select_observations(
            self.fluxes.base_path, source_id=source_id, unassigned=True
        )
        rows.sort(key=lambda row: (row["time"], row["measurement_id"]))
        return [UnassignedFluxMeasurement.model_validate(row) for row in rows]

    async def move_to_source(self, *, source_id: UUID, target_source_id: UUID) -> None:
        """Reassign pending flux measurements and cutouts to another candidate."""
        for directory in (self.fluxes.base_path, self.cutouts.base_path):
            await move_pending(directory, source_id, target_source_id)

    @asyncify
    def delete(self, measurement_id: UUID) -> None:
        """Remove a measurement from candidate history, preserving assigned flux."""
        key = str(measurement_id)
        for path, rows, matches in measurement_files(self.fluxes.base_path, key):
            detections = [
                row for row in matches if row["assignment"] in REVIEW_ASSIGNMENTS
            ]
            if not detections:
                continue
            review_only = any(
                row["assignment"] != PhotometryAssignment.ASSIGNED for row in detections
            )
            if review_only and any(measurement_files(self.cutouts.base_path, key)):
                raise CatalogConflict(
                    f"Cutout still references measurement {measurement_id}"
                )

            image_path = self.cutouts.base_path / path.name
            images = read_observations(image_path)
            promoted_images = [
                image
                for image in images
                if image["measurement_id"] == key
                and image["assignment"] == PhotometryAssignment.ASSIGNED
            ]
            if promoted_images:
                for image in promoted_images:
                    image["assignment"] = PhotometryAssignment.DETACHED
                write_observations(image_path, images)

            for row in detections:
                if row["assignment"] == PhotometryAssignment.ASSIGNED:
                    row["assignment"] = PhotometryAssignment.DETACHED
            kept = [
                row
                for row in rows
                if row["measurement_id"] != key
                or row["assignment"] not in REVIEW_ASSIGNMENTS
            ]
            write_observations(path, kept)
