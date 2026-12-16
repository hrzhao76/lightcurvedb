import astropy.units as u
import pandas as pd

from lightcurvedb.toolkit.sources.read_jpl import read_jpl


async def test_read_jpl(db_client, tmp_path):
    file_path = tmp_path / "jpl_ephem.parquet"
    data = {
        "designation": ["511 Davida", "511 Davida", "511 Davida"],
        "julian_day": [2451545.0, 2451546.0, 2451547.0],
        "ra_deg": [1.0, 1.5, 2.0],
        "dec_deg": [1.0, 1.5, 2.0],
        "flux_mJy": [1.5, 1.6, 1.7],
    }
    pd.DataFrame(data).to_parquet(file_path)
    await read_jpl(file_path, db_client)
    (sso,) = db_client.get_sso_name(name="Davida")
    assert sso.MPC_id == 511
    ephems = db_client.get_ephem_by_sso_id(sso_id=sso.sso_id)
    assert len(ephems) == 3
    for i, ephem in enumerate(ephems):
        assert ephem.time.jd == data["julian_day"][i]
        assert ephem.position.ra.deg == data["ra_deg"][i]
        assert ephem.position.dec.deg == data["dec_deg"][i]
        assert ephem.flux == data["flux_mJy"][i] * u.mJy
