"""
Tests adding and removing a measurement.
"""

import datetime
import random
import uuid

import pytest
from uuid_extensions import uuid7

from lightcurvedb.models.cutout import Cutout
from lightcurvedb.models.flags import PhotometryAssignment
from lightcurvedb.models.flux import FluxMeasurement, MeasurementMetadata
from lightcurvedb.storage.prototype.backend import Backend
from lightcurvedb.storage.timescale.flux import TimescaleFluxMeasurementStorage


@pytest.mark.asyncio(loop_scope="session")
async def test_measurement_add_and_delete(backend: Backend, setup_test_data):
    source_ids = setup_test_data
    source_id = random.choice(source_ids)

    bands = await backend.lightcurves.get_module_frequency_pairs_for_source(
        source_id=source_id
    )
    band = random.choice(bands)

    import uuid

    measurement = FluxMeasurement(
        measurement_id=uuid.uuid4(),
        source_id=source_id,
        module=band[0],
        frequency=band[1],
        time=datetime.datetime.now(tz=datetime.timezone.utc),
        flux=0.0,
        flux_err=0.0,
        ra=0.0,
        dec=0.0,
        ra_uncertainty=0.0,
        dec_uncertainty=0.0,
        extra={"bad_measurement": True},
        flags=0x80000001,
        flag_overrides=1,
    )

    measurement_id = await backend.fluxes.create(measurement=measurement)

    # Grab the lightcurve for this source and ensure that the measurement is there.
    measurements_read = await backend.lightcurves.get_instrument_lightcurve(
        source_id=source_id, module=band[0], frequency=band[1]
    )

    measurement_recovered = [
        m for m in measurements_read if m.measurement_id == measurement_id
    ][0]

    assert len(measurements_read) > 5, "Expected at least one extra in the lightcurve"

    frequency_view = await backend.lightcurves.get_frequency_lightcurve(
        source_id=source_id, frequency=band[1]
    )
    frequency_point = frequency_view[
        frequency_view.measurement_id.index(measurement_id)
    ]
    assert (frequency_point.flags, frequency_point.flag_overrides) == (0x80000001, 1)

    for x, y in zip(
        sorted(measurement.model_dump().items()),
        sorted(measurement_recovered.model_dump().items()),
    ):
        if x[0] in ["measurement_id", "dec_uncertainty", "ra_uncertainty"]:
            continue

        assert x == y, f"Expected {x} but got {y}"

    await backend.fluxes.delete(measurement_id=measurement_id)


@pytest.mark.asyncio(loop_scope="session")
async def test_timescale_measurement_upsert(backend: Backend, setup_test_data):
    if not isinstance(backend.fluxes, TimescaleFluxMeasurementStorage):
        pytest.skip("TimescaleDB-specific conflict handling")

    instrument = (await backend.instruments.get_all())[0]
    measurement = FluxMeasurement(
        measurement_id=uuid.uuid4(),
        source_id=setup_test_data[0],
        frequency=instrument.frequency,
        module=instrument.module,
        time=datetime.datetime.now(tz=datetime.timezone.utc),
        ra=1.0,
        dec=2.0,
        ra_uncertainty=0.5,
        dec_uncertainty=0.25,
        flux=3.0,
        flux_err=0.5,
        extra={"flags": ["original"]},
    )
    measurement_id = await backend.fluxes.create(measurement)
    assert measurement_id == measurement.measurement_id

    try:
        replacement = measurement.model_copy(
            update={
                "measurement_id": uuid.uuid4(),
                "ra": 4.0,
                "dec": 5.0,
                "ra_uncertainty": 0.125,
                "dec_uncertainty": 0.0625,
                "flux": 6.0,
                "flux_err": 0.25,
                "extra": MeasurementMetadata(flags=["reprocessed"]),
                "flags": 0xFFFFFFFF,
                "flag_overrides": 0x80000000,
            }
        )
        for candidate in (
            replacement,
            replacement.model_copy(
                update={"ra_uncertainty": None, "dec_uncertainty": None, "extra": None}
            ),
        ):
            assert await backend.fluxes.create(candidate) == measurement_id
            recovered = await backend.fluxes.get(measurement_id)
            expected = candidate.model_copy(update={"measurement_id": measurement_id})
            assert recovered == expected
            matching = [
                item
                for item in await backend.fluxes.get_all_for_source(
                    measurement.source_id
                )
                if item.time == measurement.time
                and item.frequency == measurement.frequency
                and item.module == measurement.module
            ]
            assert len(matching) == 1

        detection = measurement.model_copy(
            update={
                "measurement_id": uuid.uuid4(),
                "assignment": PhotometryAssignment.UNASSIGNED,
            }
        )
        assert await backend.fluxes.create(detection) == detection.measurement_id
        try:
            with pytest.raises(ValueError, match="already exists"):
                await backend.fluxes.create(detection.model_copy(update={"flux": 9.0}))
            stored = await backend.unassigned_fluxes.get(detection.measurement_id)
            assert stored.flux == detection.flux
            assert stored.assignment == PhotometryAssignment.UNASSIGNED
        finally:
            await backend.unassigned_fluxes.delete(detection.measurement_id)
    finally:
        await backend.fluxes.delete(measurement_id=measurement_id)


@pytest.mark.parametrize("bulk_insert_mode", ["unnest", "json", "csv", None])
@pytest.mark.asyncio(loop_scope="session")
async def test_measurement_multi_add_and_delete(
    backend: Backend, setup_test_data, bulk_insert_mode
):
    source_ids = setup_test_data
    source_id = random.choice(source_ids)

    bands = await backend.lightcurves.get_module_frequency_pairs_for_source(
        source_id=source_id
    )
    band = random.choice(bands)

    measurements = [
        FluxMeasurement(
            measurement_id=uuid7(),
            source_id=source_id,
            module=band[0],
            frequency=band[1],
            time=datetime.datetime.now(tz=datetime.timezone.utc),
            flux=0.0,
            flux_err=0.0,
            ra=0.0,
            dec=0.0,
            ra_uncertainty=0.0,
            dec_uncertainty=0.0,
            extra={"bad_measurement": True},
            flags=0xFFFFFFFF,
            flag_overrides=0x80000000,
        )
        for _ in range(5)
    ]

    cutouts = [
        Cutout(
            measurement_id=measurement.measurement_id,
            source_id=measurement.source_id,
            time=measurement.time,
            frequency=measurement.frequency,
            module=measurement.module,
            data=[[0.1, 0.2], [0.3, 0.4]],
            units="mJy",
        )
        for measurement in measurements
    ]

    measurement_ids = set(x.measurement_id for x in measurements)

    await backend.fluxes.create_batch(
        measurements=measurements, bulk_insert_mode=bulk_insert_mode
    )

    await backend.cutouts.create_batch(
        cutouts=cutouts, bulk_insert_mode=bulk_insert_mode
    )

    # Grab the lightcurve for this source and ensure that the measurement is there.
    measurements_read = await backend.lightcurves.get_instrument_lightcurve(
        source_id=source_id, module=band[0], frequency=band[1]
    )

    measurement_recovered = [
        m for m in measurements_read if m.measurement_id in measurement_ids
    ][0]

    for measurement_id in measurement_ids:
        assert isinstance(measurement_id, uuid.UUID), (
            f"Expected measurement ID to be a UUID but got {measurement_id}"
        )

    assert len(measurements_read) > 5, "Expected at least one extra in the lightcurve"

    for x, y in zip(
        sorted(measurements[0].model_dump().items()),
        sorted(measurement_recovered.model_dump().items()),
    ):
        if x[0] in ["measurement_id", "dec_uncertainty", "ra_uncertainty"]:
            continue

        assert x == y, f"Expected {x} but got {y}"

    for measurement_id in measurement_ids:
        await backend.cutouts.delete(measurement_id=measurement_id)
        await backend.fluxes.delete(measurement_id=measurement_id)


@pytest.mark.asyncio(loop_scope="session")
async def test_get_band_data(backend, setup_test_data):
    source_ids = setup_test_data
    source_id = random.choice(source_ids)

    bands = await backend.lightcurves.get_module_frequency_pairs_for_source(
        source_id=source_id
    )
    band = random.choice(bands)

    measurements = await backend.lightcurves.get_frequency_lightcurve(
        source_id=source_id, frequency=band[1], limit=100
    )

    for measurement in measurements:
        assert measurement.source_id == source_id
        assert measurement.frequency == band[1]


@pytest.mark.asyncio(loop_scope="session")
async def test_recent_measurements_for_non_existent_source(backend):
    measurements = await backend.lightcurves.get_frequency_lightcurve(
        source_id=uuid.uuid4(), frequency=123415, limit=100
    )
    assert len(measurements.flux) == 0
