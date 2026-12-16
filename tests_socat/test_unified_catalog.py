"""Independent clients use the same catalog and source UUIDs."""

import sqlite3
from datetime import UTC, datetime
from uuid import uuid4

import astropy.units as u
import pytest
from astropy.coordinates import ICRS
from astropy.time import Time

from lightcurvedb.client.source import source_read_all
from lightcurvedb.config import Settings
from lightcurvedb.models import Cutout, FluxMeasurement
from lightcurvedb.models.exceptions import CatalogConflict, CatalogNotFound
from lightcurvedb.models.source import Source
from socat.client.db import Client
from socat.settings import catalog_settings


def test_postgres_connection_urls(monkeypatch):
    url = (
        "postgresql://observer:p%40%2F%25@host/night%2Fsky"
        "?sslmode=verify-full&options=-c%20statement_timeout%3D3000"
    )
    assert catalog_settings(url)[1] == url
    monkeypatch.setenv("SOCAT_MODEL_DATABASE_TYPE", "postgresql")
    for name in (url, url.removeprefix("postgresql://")):
        monkeypatch.setenv("SOCAT_MODEL_DATABASE_NAME", name)
        assert catalog_settings()[1] == url


def test_memory_catalog_can_reopen_after_conflict():
    client = Client(db_url="sqlite:///:memory:")
    position = ICRS(4 * u.deg, 2 * u.deg)
    source = client.create_source(position=position)
    with pytest.raises(sqlite3.IntegrityError):
        client.create_source(position=position, source_id=source.source_id)
    reopened = Client(storage=client.storage)
    assert reopened.get_source(source_id=source.source_id) == source
    assert reopened.create_source(position=position).source_id != source.source_id


@pytest.mark.asyncio
@pytest.mark.parametrize("backend_type", ["sqlite", "parquet"])
async def test_shared_source_catalog(backend_type, tmp_path):
    settings = Settings(
        backend_type=backend_type,
        sqlite_path=tmp_path / "observations.sqlite",
        parquet_base_path=tmp_path,
    )
    client = Client(settings=settings)
    position = ICRS(359 * u.deg, 0 * u.deg)
    registered = client.create_source(
        position=position,
        flux=0 * u.mJy,
        flags={"pointing": True},
        extra={"catalog": "ACT"},
        properties={"sample": 7},
    )
    assert client.get_source(source_id=registered.source_id) == registered
    updated = client.update_source(source_id=registered.source_id, name="ACT target")
    assert updated.extra == registered.extra
    assert updated.properties == registered.properties
    async with settings.backend as backend:
        fixed = await backend.sources.get_by_socat_id(registered.source_id)
        assert (fixed.ra, fixed.flux_mjy, fixed.pointing) == (-1.0, 0.0, True)
        assert [source.source_id for source in await source_read_all(backend)] == [
            registered.source_id
        ]
        source = Source(name="Across zero", ra=1, dec=0, monitored=True)
        await backend.sources.create(source)
        assert client.get_source(source_id=source.source_id).monitored
        matches = client.get_box_fixed(
            lower_left=ICRS(359 * u.deg, -1 * u.deg),
            upper_right=ICRS(1 * u.deg, 1 * u.deg),
        )
        assert {s.source_id for s in matches} == {
            source.source_id,
            registered.source_id,
        }

    sso = client.create_sso(name="Ceres", MPC_id=1)
    t0 = Time("2025-01-01")
    point = client.create_ephem(
        sso_id=sso.sso_id, MPC_id=1, name="Ceres", time=t0, position=position
    )
    client.create_ephem(
        sso_id=sso.sso_id,
        MPC_id=1,
        name="Ceres",
        time=t0 + 1 * u.day,
        position=position,
    )
    reopened = Client(settings=settings)
    assert [
        p.ephem_id
        for p in reopened.get_ephem_points(sso_id=sso.sso_id, t_min=t0, t_max=t0)
    ] == [point.ephem_id]
    assert reopened.get_box_sso(
        lower_left=ICRS(357 * u.deg, -1 * u.deg),
        upper_right=ICRS(2 * u.deg, 1 * u.deg),
        t_min=t0,
        t_max=t0,
    ) == [sso]
    reopened.delete_sso(sso_id=sso.sso_id)
    assert client.get_ephem_by_sso_id(sso_id=sso.sso_id) == []


async def test_parquet_keeps_source_with_observations(tmp_path):
    settings = Settings(backend_type="parquet", parquet_base_path=tmp_path)
    client = Client(settings=settings)
    source = client.create_source(position=ICRS(2 * u.deg, 1 * u.deg))
    observation = dict(
        source_id=source.source_id,
        measurement_id=uuid4(),
        time=datetime(2025, 1, 1, tzinfo=UTC),
        frequency=90,
        module="i1",
    )
    flux = FluxMeasurement(
        **observation,
        ra=2,
        dec=1,
        ra_uncertainty=None,
        dec_uncertainty=None,
        flux=1,
        flux_err=0.1,
    )
    cutout = Cutout(**observation, data=[[1.0]], units="Jy")
    async with settings.backend as backend:
        await backend.fluxes.create(flux)
        with pytest.raises(CatalogConflict):
            client.delete_source(source_id=source.source_id)
        assert await backend.fluxes.get(flux.measurement_id) == flux

        await backend.cutouts.create(cutout)
        await backend.fluxes.delete(flux.measurement_id)
        with pytest.raises(CatalogConflict):
            await backend.sources.delete(source.source_id)
        assert (
            await backend.cutouts.retrieve_cutout(source.source_id, flux.measurement_id)
            == cutout
        )
        assert client.get_source(source_id=source.source_id) == source

        await backend.cutouts.delete(flux.measurement_id)
        client.delete_source(source_id=source.source_id)
        with pytest.raises(CatalogNotFound):
            client.get_source(source_id=source.source_id)


@pytest.mark.parametrize("backend_type", ["sqlite", "parquet"])
async def test_photometry_identity_is_only_returned_as_moving(backend_type, tmp_path):
    settings = Settings(
        backend_type=backend_type,
        sqlite_path=tmp_path / "catalog.sqlite",
        parquet_base_path=tmp_path,
    )
    client = Client(settings=settings)
    sso = client.create_sso(name="Ceres", MPC_id=1, flags={"monitored": True})
    time = Time("2025-01-01")
    point = client.create_ephem(
        sso_id=sso.sso_id,
        name=sso.name,
        MPC_id=1,
        time=time,
        position=ICRS(1 * u.deg, 2 * u.deg),
    )
    identity = Source(source_id=sso.sso_id, ra=0, dec=0, monitored=True, pointing=True)
    async with settings.backend as backend:
        await backend.sources.create(identity)
        box = dict(lower_left=ICRS(0 * u.deg, 0 * u.deg), upper_right=point.position)
        interval = dict(t_min=time, t_max=time)
        assert client.get_box_fixed(**box) == []
        selected = client.get_box(**box, **interval)
        assert [s.source for s in selected] == [sso]
        assert selected[0].at_time(time)[0].separation(point.position).deg == 0
        assert [s.source for s in client.get_monitored_sources(**interval)] == [sso]
        assert client.get_pointing_sources(**interval) == []
        with pytest.raises(CatalogNotFound):
            client.get_source(source_id=sso.sso_id)
        with pytest.raises(CatalogNotFound):
            client.update_source(source_id=sso.sso_id, name="stationary")
        client.delete_source(source_id=sso.sso_id)
        assert await backend.sources.get(sso.sso_id) == identity
        client.delete_sso(sso_id=sso.sso_id)
        assert client.get_box_fixed(**box) == []
        retained = await backend.sources.get(sso.sso_id)
        assert retained.ra is None and retained.dec is None
