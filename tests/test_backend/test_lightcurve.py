"""
Test whether we can get a random lightcurve.
"""

import datetime
import random
from uuid import UUID, uuid4

import pytest
import pytest_asyncio

from lightcurvedb.models import FluxMeasurement, Source
from lightcurvedb.storage.prototype.backend import Backend


@pytest.mark.asyncio(loop_scope="session")
async def test_lightcurve_read_source(backend: Backend, setup_test_data: list[UUID]):
    for source_id in random.choices(setup_test_data, k=4):
        result = await backend.lightcurves.get_source_lightcurve(
            source_id=source_id, selection_strategy="frequency"
        )
        assert result.source_id == source_id
        assert len(result.lightcurves) > 0


@pytest.mark.asyncio(loop_scope="session")
async def test_lightcurve_read_array(backend: Backend, setup_test_data: list[UUID]):
    source_id = random.choice(setup_test_data)

    result = await backend.lightcurves.get_source_lightcurve(
        source_id=source_id, selection_strategy="instrument"
    )

    assert result.source_id == source_id
    assert len(result.lightcurves) > 0


@pytest.mark.asyncio(loop_scope="session")
async def test_lightcurve_read_source_binned(
    backend: Backend, setup_test_data: list[UUID]
):
    for source_id in random.choices(setup_test_data, k=4):
        for binning_strategy in ["1 day", "7 days", "30 days"]:
            result = await backend.lightcurves.get_binned_source_lightcurve(
                source_id=source_id,
                selection_strategy="frequency",
                binning_strategy=binning_strategy,
                start_time=datetime.datetime.now() - datetime.timedelta(days=90),
                end_time=datetime.datetime.now(),
            )
            assert result.source_id == source_id
            assert len(result.lightcurves) > 0
            assert result.binning_strategy == binning_strategy


@pytest.mark.asyncio(loop_scope="session")
async def test_lightcurve_read_array_binned(
    backend: Backend, setup_test_data: list[UUID]
):
    for source_id in random.choices(setup_test_data, k=4):
        for binning_strategy in ["1 day", "7 days", "30 days"]:
            result = await backend.lightcurves.get_binned_source_lightcurve(
                source_id=source_id,
                selection_strategy="instrument",
                binning_strategy=binning_strategy,
                start_time=datetime.datetime.now() - datetime.timedelta(days=90),
                end_time=datetime.datetime.now(),
            )
            assert result.source_id == source_id
            assert len(result.lightcurves) > 0
            assert result.binning_strategy == binning_strategy


@pytest_asyncio.fixture(loop_scope="session")
async def source_with_quality_flags(backend):
    source_id = await backend.sources.create(Source(ra=0, dec=0))
    start = datetime.datetime(2000, 1, 3, tzinfo=datetime.timezone.utc)
    observations = [
        # Two eligible measurements in the same window, including one override.
        (0, 2, 3, 0, 0),
        (1, 6, 4, 0x80000000, 0x80000000),
        (2, 100, 20, 0x80000001, 1),
        # A later bin containing only a flagged observation must disappear.
        (90 * 24 * 60, 100, 20, 1, 0),
    ]
    for minute, value, error, flags, overrides in observations:
        await backend.fluxes.create(
            FluxMeasurement(
                measurement_id=uuid4(),
                source_id=source_id,
                frequency=90,
                module="i1",
                time=start + datetime.timedelta(minutes=minute),
                ra=value,
                dec=-value / 2,
                ra_uncertainty=None,
                dec_uncertainty=None,
                flux=value,
                flux_err=error,
                flags=flags,
                flag_overrides=overrides,
            )
        )

    yield source_id, start
    for measurement in await backend.fluxes.get_all_for_source(source_id):
        await backend.fluxes.delete(measurement.measurement_id)
    await backend.sources.delete(source_id)


@pytest.mark.asyncio(loop_scope="session")
async def test_binned_lightcurves_exclude_only_active_flags(
    backend, source_with_quality_flags
):
    source_id, start = source_with_quality_flags
    assert len(await backend.fluxes.get_all_for_source(source_id)) == 4
    for strategy in ["frequency", "instrument"]:
        for interval in ["1 day", "7 days", "30 days"]:
            result = await backend.lightcurves.get_binned_source_lightcurve(
                source_id=source_id,
                selection_strategy=strategy,
                binning_strategy=interval,
                start_time=start,
                end_time=start + datetime.timedelta(days=120),
            )
            (curve,) = result.lightcurves.values()
            assert curve.flux
            assert set(curve.flux) == {4}
            assert set(curve.ra) == {4}
            assert set(curve.dec) == {-2}
            assert set(curve.flux_err) == {2.5}
