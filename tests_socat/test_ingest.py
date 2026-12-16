"""
Test ingestion of catalogs of various types.
"""

import os
import pickle
import sys

import numpy as np
import pandas as pd
import pytest
from astropy import units as u
from astropy.coordinates import ICRS
from astropy.io import fits
from pytest import fixture

from lightcurvedb.toolkit.sources import (
    actfits,
    jplparquet,
    mpc_ingest,
    textingest,
    webskycsv,
)
from socat.client.mock import Client as MockClient
from socat.client.settings import SOCatClientSettings


@fixture
def act_fits_catalog(tmp_path):
    # Astropy tables are just numpy recarrays; create one with
    # decDeg, raDeg, fluxJy, name columns
    n_sources = 10

    data = np.zeros(
        n_sources,
        dtype=[("raDeg", "f8"), ("decDeg", "f8"), ("fluxJy", "f8"), ("name", "S20")],
    )
    data["raDeg"] = np.random.uniform(0, 360, n_sources)
    data["decDeg"] = np.random.uniform(-90, 90, n_sources)
    data["fluxJy"] = np.random.uniform(0.1, 10.0, n_sources)
    data["name"] = np.array([f"Source_{i}" for i in range(n_sources)], dtype="S20")

    hdu = fits.BinTableHDU(data)
    fits_path = tmp_path / "act_catalog.fits"
    hdu.writeto(fits_path)

    yield fits_path

    os.remove(fits_path)


@fixture
def text_catalog(tmp_path):
    # Create a simple text catalog with ra, dec, flux, name columns
    n_sources = 10
    data = np.zeros(
        n_sources,
        dtype=[("ra", "f8"), ("dec", "f8"), ("name", "U20"), ("monitored", "U20")],
    )
    data["ra"] = np.random.uniform(0, 360, n_sources)
    data["dec"] = np.random.uniform(-90, 90, n_sources)
    data["name"] = np.array([f"Source_{i}" for i in range(n_sources)], dtype="U20")
    data["monitored"] = np.random.choice(["True", "False"], size=n_sources)

    data = pd.DataFrame(data)
    text_path = tmp_path / "text_catalog.txt"
    data.to_csv(text_path, index=False)

    yield text_path

    os.remove(text_path)


def test_ingest_act_fits(act_fits_catalog):
    client = MockClient()
    n_ingested = actfits.ingest_fits_file(client, act_fits_catalog)
    assert n_ingested == 10

    # Verify that the sources are in the client
    sources = client.get_box_fixed(
        lower_left=ICRS(ra=0 * u.deg, dec=-90 * u.deg),
        upper_right=ICRS(ra=359.999 * u.deg, dec=90 * u.deg),
    )
    assert len(sources) == 10

    # Verify that the source properties match
    for i, source in enumerate(sources):
        assert source.name == f"Source_{i}"
        assert 0.1 * u.Jy <= source.flux <= 10.0 * u.Jy
        assert 0.0 <= source.position.ra.deg <= 360.0
        assert -90.0 <= source.position.dec.deg <= 90.0


def test_ingest_text_catalog(text_catalog):
    client = MockClient()
    n_ingested = textingest.ingest_text_file(client, text_catalog)
    assert n_ingested == 10

    # Verify that the sources are in the client
    sources = client.get_box_fixed(
        lower_left=ICRS(ra=0 * u.deg, dec=-90 * u.deg),
        upper_right=ICRS(ra=359.999 * u.deg, dec=90 * u.deg),
    )
    assert len(sources) == 10

    # Verify that the source properties match
    for i, source in enumerate(sources):
        assert source.name == f"Source_{i}"
        assert 0.0 <= source.position.ra.deg <= 360.0
        assert -90.0 <= source.position.dec.deg <= 90.0
        assert source.monitored in [True, False]


def test_ingest_websky(db_client, tmp_path):
    path = tmp_path / "sources.csv"
    pd.DataFrame({"RA(deg)": [-2.0], "dec(deg)": [4.0], "flux(Jy)": [0.5]}).to_csv(
        path, index=False
    )
    assert webskycsv.ingest_csv_file(db_client, path) == 1
    (source,) = db_client.get_box_fixed(
        lower_left=ICRS(357 * u.deg, 3 * u.deg),
        upper_right=ICRS(359 * u.deg, 5 * u.deg),
    )
    assert source.position.ra.deg == 358
    assert source.flux == 0.5 * u.Jy


@pytest.mark.parametrize(
    ("ingester", "columns"),
    [
        (jplparquet, {"julian_day": [2451545.0], "ra_deg": [2.0], "dec_deg": [3.0]}),
        (
            mpc_ingest,
            {
                "encke_id": ["511 Davida"],
                "time_utc": ["2000-01-01T12:00:00"],
                "skycoord.ra": [2.0],
                "skycoord.dec": [3.0],
                "delta": [1.0],
            },
        ),
    ],
)
def test_ephemeris_cli(ingester, columns, db_client, database, tmp_path, monkeypatch):
    path = tmp_path / "ephemeris.parquet"
    pd.DataFrame({"designation": ["511 Davida"], **columns}).to_parquet(path)
    monkeypatch.setenv("SOCAT_CLIENT_CLIENT_TYPE", "db")
    monkeypatch.setenv("SOCAT_MODEL_DATABASE_TYPE", "sqlite")
    monkeypatch.setenv("SOCAT_MODEL_DATABASE_NAME", str(database))
    monkeypatch.setattr(sys, "argv", [ingester.__name__, "-f", str(path)])
    ingester.main()
    (source,) = db_client.get_sso_name(name="Davida")
    (point,) = db_client.get_ephem_by_sso_id(sso_id=source.sso_id)
    assert point.MPC_id == 511
    assert point.time.jd == 2451545.0
    assert point.position.ra.deg == 2.0

    output = tmp_path / "ephemeris.pickle"
    monkeypatch.setattr(sys, "argv", [*sys.argv, "-o", str(output)])
    ingester.main()
    with output.open("rb") as handle:
        exported = pickle.load(handle)
    (mock_sso,) = exported["solar_system"].get_sso_name(name="Davida")
    (mock_point,) = exported["ephem"].catalog.values()
    assert mock_point.sso_id == mock_sso.sso_id
    assert mock_point.time == point.time

    monkeypatch.setenv("SOCAT_CLIENT_CLIENT_TYPE", "pickle")
    monkeypatch.setenv("SOCAT_CLIENT_PICKLE_PATH", str(output))
    exported_client = SOCatClientSettings().client
    (target,) = exported_client.get_box(
        lower_left=ICRS(1 * u.deg, 2 * u.deg),
        upper_right=ICRS(3 * u.deg, 4 * u.deg),
        t_min=point.time,
        t_max=point.time,
    )
    assert target.source.sso_id == mock_sso.sso_id
    assert target.at_time(point.time)[0].separation(point.position) < 1 * u.mas

    monkeypatch.delenv("SOCAT_CLIENT_PICKLE_PATH", raising=False)
    monkeypatch.setattr(sys, "argv", [ingester.__name__, "-f", str(path)])
    with pytest.raises(SystemExit) as missing_destination:
        ingester.main()
    assert missing_destination.value.code == 2

    configured = tmp_path / "catalog.pickle"
    with configured.open("wb") as handle:
        pickle.dump(MockClient(), handle)
    monkeypatch.setenv("SOCAT_CLIENT_PICKLE_PATH", str(configured))
    ingester.main()
    with configured.open("rb") as handle:
        stored = pickle.load(handle)
    (stored_sso,) = stored.get_sso_name(name="Davida")
    assert stored_sso.MPC_id == 511


@pytest.mark.parametrize(
    "encke_ids",
    [[1.0, None, None], pd.array([2**53 + 1, None, None], dtype="Int64")],
)
def test_mpc_preserves_numbered_and_provisional_objects(db_client, tmp_path, encke_ids):
    path = tmp_path / "provisional.parquet"
    pd.DataFrame(
        {
            "designation": [None, "2011 KE", "2012 AA"],
            "encke_id": encke_ids,
            "time_utc": ["2000-01-01T12:00:00"] * 3,
            "skycoord.ra": [1.0, 2.0, 6.0],
            "skycoord.dec": [0.0] * 3,
            "delta": [1.0] * 3,
        }
    ).to_parquet(path)
    mpc_ingest.ingest_mpc_parquet_file(db_client, path)
    (numbered,) = db_client.get_sso_MPC_id(MPC_id=int(encke_ids[0]))
    (point,) = db_client.get_ephem_by_sso_id(sso_id=numbered.sso_id)
    assert point.MPC_id == int(encke_ids[0])
    assert point.position.ra.deg == 1.0
    for designation, ra in (("2011 KE", 2.0), ("2012 AA", 6.0)):
        (source,) = db_client.get_sso_name(name=designation)
        (point,) = db_client.get_ephem_by_sso_id(sso_id=source.sso_id)
        assert point.MPC_id is None
        assert point.position.ra.deg == ra


@pytest.mark.parametrize("invalid_id", [None, 1.5])
def test_mpc_rejects_invalid_identity_before_ingest(mock_client, tmp_path, invalid_id):
    path = tmp_path / "invalid.parquet"
    pd.DataFrame(
        {
            "designation": ["Ceres", None],
            "encke_id": [1, invalid_id],
            "time_utc": ["2000-01-01T12:00:00"] * 2,
            "skycoord.ra": [1.0, 2.0],
            "skycoord.dec": [0.0, 0.0],
            "delta": [1.0, 1.0],
        }
    ).to_parquet(path)
    with pytest.raises(ValueError, match="designation"):
        mpc_ingest.ingest_mpc_parquet_file(mock_client, path)
    assert not mock_client.sso.catalog
    assert not mock_client.ephem.catalog


@pytest.mark.parametrize("invalid_designation", [None, "   "])
def test_jpl_rejects_invalid_identity_before_ingest(
    mock_client, tmp_path, invalid_designation
):
    path = tmp_path / "invalid.parquet"
    pd.DataFrame(
        {
            "designation": ["1 Ceres", invalid_designation],
            "julian_day": [2451545.0, 2451546.0],
            "ra_deg": [1.0, 2.0],
            "dec_deg": [0.0, 0.0],
        }
    ).to_parquet(path)
    with pytest.raises(ValueError, match="designation"):
        jplparquet.ingest_jpl_parquet_file(mock_client, path)
    assert not mock_client.sso.catalog
    assert not mock_client.ephem.catalog
