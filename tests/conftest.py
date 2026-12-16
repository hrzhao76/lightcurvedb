"""
Sets up a testcontainer with a few lightcurves and cut-outs in it for
testing purposes.
"""

from pytest import fixture as sync_fixture
from pytest_asyncio import fixture as async_fixture
from testcontainers.postgres import PostgresContainer

from lightcurvedb.config import Settings
from lightcurvedb.storage.prototype.backend import Backend


@sync_fixture(scope="session")
def postgres_database():
    """
    Sets up a testcontainer PostgreSQL database for the session.
    """
    with PostgresContainer(
        image="postgres:18",
        username="postgres",
        password="password",
        dbname="test_lightcurvedb",
    ) as container:
        yield container


@sync_fixture(scope="session")
def timescale_database():
    """
    Sets up a testcontainer PostgreSQL database for the session.
    """
    with PostgresContainer(
        image="timescale/timescaledb:latest-pg18",
        username="postgres",
        password="password",
        dbname="test_lightcurvedb",
    ) as container:
        yield container


@async_fixture(scope="session", params=["parquet", "sqlite", "postgres", "timescale"])
async def backend(request, tmp_path_factory):
    engine = request.param
    if engine in ("postgres", "timescale"):
        database = request.getfixturevalue(f"{engine}_database")
        settings = Settings(
            backend_type=engine,
            postgres_host=database.get_container_host_ip(),
            postgres_port=database.get_exposed_port(5432),
            postgres_db="test_lightcurvedb",
        )
    else:
        directory = tmp_path_factory.mktemp(engine)
        settings = Settings(
            backend_type=engine,
            parquet_base_path=directory,
            sqlite_path=directory / "lightcurvedb.sqlite",
        )
    async with settings.backend as backend:
        yield backend


@async_fixture(scope="session", autouse=True)
async def setup_test_data(backend: Backend):
    import random
    from datetime import datetime, timedelta

    from lightcurvedb.models.instrument import Instrument
    from lightcurvedb.simulation import cutouts as sim_cutouts
    from lightcurvedb.simulation import fluxes as sim_fluxes
    from lightcurvedb.simulation import sources as sim_sources

    test_instruments = [
        Instrument(
            frequency=band_frequency,
            module="i1",
            telescope="lat",
            instrument="latr",
            details={
                "comissioning_date": "2023-05-14",
            },
        )
        for band_frequency in [30, 40, 90, 150, 220, 280]
    ]
    await backend.instruments.create_batch(test_instruments)

    source_ids = await sim_sources.create_fixed_sources(64, backend=backend)

    instruments = await backend.instruments.get_all()

    for source_id in source_ids:
        source = await backend.sources.get(source_id)
        usable_bands = random.sample(instruments, k=4)

        await sim_fluxes.generate_fluxes_fixed_source(
            source=source,
            instruments=usable_bands,
            backend=backend,
            start_time=datetime.now(),
            cadence=timedelta(days=1),
            number=random.randint(10, 16),
        )

    # Generate cutouts for only the first source.
    for frequency in [30, 40, 90, 150, 220, 280]:
        fluxes = await backend.lightcurves.get_frequency_lightcurve(
            source_id=source_ids[0], frequency=frequency, limit=1024
        )

        if len(fluxes) == 0:
            continue

        cutouts = [sim_cutouts.create_cutout(nside=32, flux=flux) for flux in fluxes]
        _ = await backend.cutouts.create_batch(cutouts, bulk_insert_mode="json")

    yield source_ids
