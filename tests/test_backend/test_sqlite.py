"""SQLite transactions spanning observation and catalog operations."""

import asyncio
import sqlite3
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from lightcurvedb.client.source import source_read_in_radius
from lightcurvedb.config import Settings
from lightcurvedb.models import (
    CandidateDecisionCommand,
    Instrument,
    Source,
    UnassignedFluxMeasurement,
    UnassignedSource,
)
from lightcurvedb.models.mapcat import DepthOneMap


@pytest.fixture(autouse=True)
def setup_test_data():
    """Each test owns its SQLite database."""


@pytest.mark.parametrize("cancel", [False, True], ids=["commit", "cancel"])
async def test_providers_wait_for_shared_connection(cancel):
    settings = Settings(backend_type="sqlite", sqlite_path=":memory:")
    now = datetime.now(UTC)
    record = DepthOneMap(
        map_name="scan",
        tube_slot="i1",
        frequency="f090",
        ctime=now,
        start_time=now,
        stop_time=now,
    )
    staged = Source(ra=1, dec=2)
    independent = Source(ra=3, dec=4)
    instrument = Instrument(
        module="i1", frequency=90, telescope="lat", instrument="latr", details={}
    )
    async with settings.backend as db:
        ready, finish = asyncio.Event(), asyncio.Event()

        async def register():
            async with db.sources.connection.transaction():
                await db.maps.create(record)
                await db.sources.create(staged)
                await db.maps.setup()
                ready.set()
                await finish.wait()

        async with asyncio.timeout(5), asyncio.TaskGroup() as group:
            registration = group.create_task(register())
            await ready.wait()
            read = group.create_task(
                db.sources.fixed_sources(source_id=staged.source_id)
            )
            source_write = group.create_task(db.sources.create(independent))
            instrument_write = group.create_task(db.instruments.create(instrument))
            await asyncio.sleep(0)
            assert not any(t.done() for t in (read, source_write, instrument_write))
            if cancel:
                registration.cancel()
            else:
                finish.set()

        assert read.result() == ([] if cancel else [staged])
        assert await db.maps.find(DepthOneMap) == ([] if cancel else [record])
        assert await db.sources.get(independent.source_id) == independent
        assert await db.instruments.get_all() == [instrument]


async def test_failed_nested_source_batch_leaves_outer_transaction_usable():
    settings = Settings(backend_type="sqlite", sqlite_path=":memory:")
    kept = Source(ra=1, dec=2)
    async with settings.backend as db:
        async with db.sources.connection.transaction():
            await db.sources.create(kept)
            with pytest.raises(sqlite3.IntegrityError):
                await db.sources.create_batch([Source(ra=3, dec=4), kept])
            assert await db.sources.get_all() == [kept]
        assert await db.sources.get_all() == [kept]


@pytest.mark.parametrize("hold_write", [True, False], ids=["writer", "reader"])
@pytest.mark.parametrize("cancel", [False, True], ids=["commit", "cancel"])
async def test_write_waits_for_another_backend(tmp_path, hold_write, cancel):
    settings = Settings(backend_type="sqlite", sqlite_path=tmp_path / "shared.db")
    source = Source(ra=1, dec=2)
    async with settings.backend as first, settings.backend as second:
        async with asyncio.TaskGroup() as group:
            async with first.sources.connection.transaction(write=hold_write):
                assert await first.sources.get_all() == []
                write = group.create_task(second.sources.create(source))
                await asyncio.sleep(0)
                assert not write.done()
                if cancel:
                    write.cancel()
        assert await first.sources.get_all() == ([] if cancel else [source])
        if cancel:
            await second.sources.create(source)
            assert await first.sources.get(source.source_id) == source


@pytest.mark.asyncio
async def test_source_search_at_longitude_boundary_and_poles(tmp_path):
    settings = Settings(backend_type="sqlite", sqlite_path=tmp_path / "sky.db")
    positions = [(-180, 0), (179, 0), (-179, 0), (0, 0), (130, 89), (-80, -90)]
    async with settings.backend as db:
        await db.sources.create_batch([Source(ra=ra, dec=dec) for ra, dec in positions])
        for center, radius, expected in [
            ((-180, 0), 1, positions[:3]),
            ((180, 0), 1, positions[:3]),
            ((0, 90), 1, [(130, 89)]),
            ((0, 89), 1, [(130, 89)]),
            ((0, -90), 1, [(-80, -90)]),
            ((0, 0), 180, positions),
        ]:
            matches = await source_read_in_radius(center, radius, db)
            assert {(s.ra, s.dec) for s in matches} == set(expected)


@pytest.mark.asyncio
async def test_failed_promotion_rolls_back_across_reopen(tmp_path):
    settings = Settings(backend_type="sqlite", sqlite_path=tmp_path / "review.db")
    now = datetime.now(UTC)
    candidate = UnassignedSource(
        source_id=uuid4(), ra=1, dec=2, first_seen=now, last_seen=now
    )
    measurement = UnassignedFluxMeasurement(
        source_id=candidate.source_id,
        measurement_id=uuid4(),
        ra=1,
        dec=2,
        ra_uncertainty=None,
        dec_uncertainty=None,
        frequency=90,
        module="i1",
        time=now,
        flux=3,
        flux_err=0.1,
    )
    async with settings.backend as db:
        await db.instruments.create(
            Instrument(
                module="i1",
                frequency=90,
                telescope="lat",
                instrument="latr",
                details={},
            )
        )
        await db.unassigned_sources.create(candidate)
        await db.unassigned_fluxes.create(measurement)
        db.sources.connection.execute(
            """CREATE TRIGGER reject_decision BEFORE UPDATE OF status ON sources
               BEGIN SELECT RAISE(ABORT, 'review interrupted'); END"""
        )

        with pytest.raises(sqlite3.IntegrityError, match="review interrupted"):
            await db.unassigned_sources.decide(
                CandidateDecisionCommand(
                    source_id=candidate.source_id,
                    expected_version=1,
                    reviewer="tester",
                    outcome="novel",
                    novel_name="New source",
                )
            )
    async with settings.backend as db:
        assert await db.sources.get_all() == []
        assert await db.unassigned_sources.get(candidate.source_id) == candidate
        assert await db.unassigned_fluxes.get(measurement.measurement_id) == measurement
        assert await db.fluxes.observed_source_ids() == []
