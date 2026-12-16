"""Map catalog workflows on standalone SQLite and Parquet installations."""

from argparse import Namespace
from datetime import UTC, datetime

import h5py
import numpy as np
import pytest
from astropy import units as u
from astropy.coordinates import ICRS
from pixell import enmap

from lightcurvedb.client.maps import get_maps_by_coverage
from lightcurvedb.client.sync import StorageClient
from lightcurvedb.config import Settings
from lightcurvedb.models.mapcat import (
    DepthOneCoadd,
    DepthOneMap,
    PlanetMap,
    PlanetMapFit,
    PointingResidual,
    TimeDomainProcessing,
)
from lightcurvedb.models.pointing import ConstantPointingModel
from lightcurvedb.toolkit.maps import act, mapmaking, reset, update_sky_coverage


@pytest.fixture(params=["sqlite", "parquet"])
def client(request, tmp_path):
    settings = Settings(
        backend_type=request.param,
        sqlite_path=tmp_path / "catalog.sqlite",
        parquet_base_path=tmp_path / "data",
    )
    with StorageClient(settings) as client:
        yield client


def test_act_ingest_and_coverage(client, tmp_path):
    records = client.backend.maps
    base = tmp_path / "depth1_1505603190_pa4_f090"
    with h5py.File(str(base) + "_info.hdf", "w") as info:
        info["array"] = np.bytes_("pa4_f090")
        info["ids"] = [b"obs_1505603190_pa4"]
        info["t"] = 1505603190.0
        info["period"] = [1505603000.0, 1505604000.0]
        info["box"] = [[0.0, 0.0], [1.0, 1.0]]
    shape, wcs = enmap.geometry(pos=[3, 23], shape=(3, 3), res=0.2, deg=True)
    product = enmap.ones(shape, wcs)
    enmap.write_map(str(base) + "_map.fits", product)
    enmap.write_map(str(base) + "_time.fits", product)

    act.core(
        client, Namespace(glob="*_map.fits", relative_to=tmp_path, telescope="act")
    )
    maps = client.call(records.find, DepthOneMap, frequency="f090")
    assert len(maps) == 1
    dmap = maps[0]
    assert str(dmap.coverage_path) == base.name + "_map.fits"
    assert mapmaking.maps_containing_obs("obs_1505603190_pa4", client) == maps
    update_sky_coverage.core(client, relative_to=tmp_path)
    point = ICRS(ra=23 * u.deg, dec=3 * u.deg)
    assert get_maps_by_coverage(point, client) == maps

    enmap.write_map(str(base) + "_time.fits", product * 0)
    update_sky_coverage.core(client, relative_to=tmp_path)
    assert get_maps_by_coverage(point, client) == maps
    update_sky_coverage.core(client, relative_to=tmp_path, replace=True)
    assert get_maps_by_coverage(point, client) == []

    fit = ConstantPointingModel(ra_offset=0.1 * u.deg, dec_offset=0.5 * u.deg)
    client.call(
        records.create,
        PointingResidual(map_id=dmap.map_id, residual_model=fit),
    )
    map_status = client.call(
        records.create,
        TimeDomainProcessing(map_id=dmap.map_id, processing_status="failed"),
    )
    coadd = client.call(
        records.create,
        DepthOneCoadd(
            coadd_name="nightly",
            coadd_type="night",
            map_path="coadds/night.fits",
            frequency=dmap.frequency,
            ctime=dmap.ctime,
            start_time=dmap.start_time,
            stop_time=dmap.stop_time,
        ),
    )
    coadd_status = client.call(
        records.create,
        TimeDomainProcessing(coadd_id=coadd.coadd_id, processing_status="failed"),
    )
    options = Namespace(
        map_id=None,
        coadd_id=[coadd.coadd_id],
        start_time=None,
        end_time=None,
        from_status="failed",
        status=None,
    )
    reset.core(client, options)
    assert not client.call(records.find, TimeDomainProcessing, coadd_id=coadd.coadd_id)

    client.call(records.create, coadd_status)
    client.call(records.delete, DepthOneCoadd, coadd_id=coadd.coadd_id)
    assert client.call(records.find, TimeDomainProcessing) == [map_status]
    (residual,) = client.call(records.find, PointingResidual, map_id=dmap.map_id)
    assert residual.residual_model == fit


def test_planet_fit_uses_full_observation_key(client):
    records = client.backend.maps
    key = dict(
        obs_id="obs", telescope="lat", freq_channel="f090", wafer="w1", source="Mars"
    )
    first = PlanetMap(
        **key,
        ctime=datetime.now(UTC),
        Tmap_variance=0.25,
        proc=[{"filter": "lowpass"}],
        detnum=[2],
        detid=["a", "b"],
    )
    second = first.model_copy(update={"freq_channel": "f150"})
    client.call(records.create, first)
    client.call(records.create, second)
    client.call(records.create, PlanetMapFit(**key, peak=1.25))
    client.call(records.delete, PlanetMap, **{**key, "freq_channel": "f150"})
    assert client.call(records.find, PlanetMapFit) == [PlanetMapFit(**key, peak=1.25)]
    assert client.call(records.find, PlanetMap) == [first]
    client.call(records.delete, PlanetMap, **key)
    assert not client.call(records.find, PlanetMapFit)
