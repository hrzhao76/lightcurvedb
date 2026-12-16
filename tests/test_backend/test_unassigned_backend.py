"""
Tests for unassigned source storage.
"""

from datetime import datetime, timezone
from io import BytesIO
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from lightcurvedb.models import (
    Cutout,
    FluxMeasurement,
    PhotometryAssignment,
    Source,
    UnassignedFluxMeasurement,
    UnassignedMeasurementMetadata,
    UnassignedSource,
    UnassignedSourceMetadata,
)


@pytest.mark.asyncio(loop_scope="session")
async def test_unassigned_source_and_measurements(backend):
    assert backend.unassigned_sources is not None
    assert backend.unassigned_fluxes is not None

    now = datetime.now(timezone.utc)
    source = UnassignedSource(
        source_id=uuid4(),
        ra=12.5,
        dec=-34.5,
        first_seen=now,
        last_seen=now,
        extra=UnassignedSourceMetadata(flags=["blind_search"]),
    )

    source_id = await backend.unassigned_sources.create(source)
    source_read = await backend.unassigned_sources.get(source_id)

    assert source_read == source
    assert source_read.status == "unmatched"

    measurement = UnassignedFluxMeasurement(
        measurement_id=uuid4(),
        source_id=source_id,
        frequency=30,
        module="i1",
        time=now,
        ra=12.5,
        dec=-34.5,
        ra_uncertainty=0.01,
        dec_uncertainty=0.01,
        flux=1.5,
        flux_err=0.2,
        extra=UnassignedMeasurementMetadata(flags=["candidate"], map_id="test-map"),
        flags=0x80000001,
        flag_overrides=1,
    )

    measurement_id = await backend.unassigned_fluxes.create(measurement)
    catalog_id = await backend.sources.create(Source(ra=source.ra, dec=source.dec))
    assigned = measurement.model_copy(
        update={
            "measurement_id": uuid4(),
            "source_id": catalog_id,
            "assignment": PhotometryAssignment.DETACHED,
        }
    )
    await backend.unassigned_fluxes.create(assigned)

    measurement_read = await backend.unassigned_fluxes.get(measurement_id)
    measurements = await backend.unassigned_fluxes.get_for_source(source_id)

    assert measurement_read == measurement
    assert measurements == [measurement]
    (catalog_measurement,) = await backend.fluxes.get_all_for_source(catalog_id)
    assert catalog_measurement.model_dump() == assigned.model_dump()
    for grouping in ("frequency", "instrument"):
        lightcurve = await backend.lightcurves.get_source_lightcurve(
            catalog_id, grouping
        )
        (curve,) = lightcurve.lightcurves.values()
        assert curve.measurement_id == [assigned.measurement_id]
        assert curve[0].assignment == PhotometryAssignment.DETACHED

    await backend.unassigned_fluxes.delete(measurement_id)
    await backend.fluxes.delete(assigned.measurement_id)
    await backend.unassigned_sources.delete(source_id)
    await backend.sources.delete(catalog_id)


@pytest.mark.asyncio(loop_scope="session")
async def test_unassigned_sources_in_radius_are_status_filtered_and_ordered(backend):
    now = datetime.now(timezone.utc)
    centre = UnassignedSource(
        source_id=uuid4(),
        ra=179.9,
        dec=0.0,
        first_seen=now,
        last_seen=now,
    )
    nearby = centre.model_copy(update={"source_id": uuid4(), "ra": -180.0})
    far = centre.model_copy(update={"source_id": uuid4(), "ra": -179.7})
    inactive = centre.model_copy(
        update={"source_id": uuid4(), "ra": 179.95, "status": "noise"}
    )
    for source in (centre, nearby, far, inactive):
        await backend.unassigned_sources.create(source)

    matches = await backend.unassigned_sources.get_in_radius(
        ra=centre.ra,
        dec=centre.dec,
        radius_arcmin=10.0,
        status="unmatched",
    )

    assert [source.source_id for source in matches] == [
        centre.source_id,
        nearby.source_id,
    ]

    for source in (centre, nearby, far, inactive):
        await backend.unassigned_sources.delete(source.source_id)


@pytest.mark.parametrize(
    ("flux_mode", "cutout_mode"),
    [
        ("json", "text"),
        ("unnest", "json"),
        ("csv", "csv"),
        ("parquet-csv", "rowwise"),
        ("parquet-duckdb", "json"),
    ],
)
@pytest.mark.asyncio(loop_scope="session")
async def test_mixed_assignment_upload(backend, flux_mode, cutout_mode):
    """A batch can contain both catalog photometry and candidate detections."""
    now = datetime.now(timezone.utc)
    source = Source(ra=12.5, dec=-34.5)
    await backend.sources.create(source)
    candidate_id = await backend.unassigned_sources.create(
        UnassignedSource(
            source_id=uuid4(),
            ra=source.ra,
            dec=source.dec,
            first_seen=now,
            last_seen=now,
        )
    )
    assigned = FluxMeasurement(
        measurement_id=uuid4(),
        source_id=source.source_id,
        frequency=30,
        module="i1",
        time=now,
        ra=source.ra,
        dec=source.dec,
        ra_uncertainty=None,
        dec_uncertainty=None,
        flux=1.25,
        flux_err=0.5,
    )
    candidate = assigned.model_copy(
        update={
            "measurement_id": uuid4(),
            "source_id": candidate_id,
            "assignment": PhotometryAssignment.UNASSIGNED,
        }
    )
    catalog = [assigned] + [
        assigned.model_copy(update={"measurement_id": uuid4(), "assignment": state})
        for state in (PhotometryAssignment.ASSIGNED, PhotometryAssignment.DETACHED)
    ]
    noise = candidate.model_copy(
        update={"measurement_id": uuid4(), "assignment": PhotometryAssignment.NOISE}
    )
    observations = [*catalog, candidate, noise]
    if flux_mode.startswith("parquet-"):
        rows = [row.model_dump(mode="json", exclude={"extra"}) for row in observations]
        upload = BytesIO()
        pq.write_table(pa.Table.from_pylist(rows), upload)
        upload.seek(0)
        await backend.fluxes.ingest_dataframe(
            upload, flux_mode.removeprefix("parquet-")
        )
    else:
        await backend.fluxes.create_batch(observations, flux_mode)
    cutouts = [
        Cutout(
            measurement_id=row.measurement_id,
            source_id=row.source_id,
            frequency=row.frequency,
            module=row.module,
            time=row.time,
            units="mJy",
            data=[[row.flux]],
            assignment=row.assignment,
        )
        for row in observations
    ]
    await backend.cutouts.create_batch(cutouts, cutout_mode)

    stored = await backend.fluxes.get_all_for_source(source.source_id)
    assert {row.measurement_id: row.assignment for row in stored} == {
        row.measurement_id: row.assignment for row in catalog
    }
    assert await backend.fluxes.get_all_for_source(candidate_id) == []
    pending = await backend.unassigned_fluxes.get_for_source(candidate_id)
    assert {row.measurement_id: row.assignment for row in pending} == {
        candidate.measurement_id: PhotometryAssignment.UNASSIGNED,
        noise.measurement_id: PhotometryAssignment.NOISE,
    }
    catalog_cutouts = await backend.cutouts.retrieve_cutouts_for_source(
        source.source_id
    )
    assert {row.measurement_id: row.assignment for row in catalog_cutouts} == {
        row.measurement_id: row.assignment for row in catalog
    }
    review_cutouts = await backend.cutouts.retrieve_cutouts_for_source(
        candidate_id, unassigned=True
    )
    assert {row.measurement_id: row.assignment for row in review_cutouts} == {
        row.measurement_id: row.assignment for row in pending
    }

    for cutout in cutouts:
        await backend.cutouts.delete(cutout.measurement_id)
    for row in catalog:
        if row.assignment == PhotometryAssignment.ASSIGNED:
            await backend.unassigned_fluxes.delete(row.measurement_id)
        await backend.fluxes.delete(row.measurement_id)
    await backend.unassigned_fluxes.delete(candidate.measurement_id)
    await backend.unassigned_fluxes.delete(noise.measurement_id)
    await backend.sources.delete(source.source_id)
    await backend.unassigned_sources.delete(candidate_id)
