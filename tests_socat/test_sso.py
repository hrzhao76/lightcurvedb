"""
Test the solar system object functions
"""

import astropy.units as u
import pytest
import uuid7 as uuid
from astropy.coordinates import ICRS
from astropy.time import Time

from socat import core


@pytest.mark.asyncio
async def test_add_and_retrieve(db_client):
    position = ICRS(1 * u.deg, 1 * u.deg)
    flux = 1.5 * u.mJy
    time = Time("2025-01-01T00:00:00.00")
    sso_id = (
        await core.create_sso(name="Davida", MPC_id=511, session=db_client)
    ).sso_id

    ephem_id = (
        await core.create_ephem(
            sso_id=sso_id,
            MPC_id=511,
            name="Davida",
            time=time,
            position=position,
            flux=flux,
            session=db_client,
        )
    ).ephem_id

    sso = await core.get_sso(sso_id, session=db_client)
    ephem = await core.get_ephem(ephem_id, session=db_client)

    assert sso.sso_id == sso_id
    assert sso.name == "Davida"
    assert sso.MPC_id == 511

    assert ephem.ephem_id == ephem_id
    assert ephem.sso_id == sso_id
    assert ephem.MPC_id == 511
    assert ephem.name == "Davida"
    assert ephem.time.unix == 1735689600.0
    assert ephem.position.ra.value == 1.0
    assert ephem.position.dec.value == 1.0
    assert ephem.flux == flux

    sso = await core.get_sso_name(sso_name="Davida", session=db_client)

    assert len(sso) == 1
    assert sso[0].sso_id == sso_id
    assert sso[0].name == "Davida"
    assert sso[0].MPC_id == 511

    sso = await core.get_sso_MPC_id(MPC_id=511, session=db_client)

    assert len(sso) == 1
    assert sso[0].sso_id == sso_id
    assert sso[0].name == "Davida"
    assert sso[0].MPC_id == 511

    # Check individual ephem deletion works
    ephem_id = (
        await core.create_ephem(
            sso_id=sso_id,
            MPC_id=511,
            name="Davida",
            time=time + 100 * u.s,
            position=position,
            flux=flux,
            session=db_client,
        )
    ).ephem_id

    await core.delete_ephem(ephem_id, session=db_client)

    await core.delete_sso(sso_id, session=db_client)

    # Check the cascades work
    with pytest.raises(ValueError):
        ephem = await core.get_ephem(ephem_id, session=db_client)
        if ephem is None:
            raise ValueError("Not found")


@pytest.mark.asyncio
async def test_update(db_client):
    position = ICRS(1 * u.deg, 1 * u.deg)
    flux = 1.5 * u.mJy
    time = Time("2025-01-01T00:00:00.00")
    sso_id = (
        await core.create_sso(name="Davida", MPC_id=511, session=db_client)
    ).sso_id

    ephem_id = (
        await core.create_ephem(
            sso_id=sso_id,
            MPC_id=511,
            name="Davida",
            time=time,
            position=position,
            flux=flux,
            session=db_client,
        )
    ).ephem_id

    position = ICRS(0 * u.deg, 0 * u.deg)
    flux = 2.5 * u.mJy
    time = Time("2025-01-02T00:00:00.00")
    sso = await core.update_sso(
        sso_id=sso_id, name="Diotima", MPC_id=423, session=db_client
    )
    ephem = await core.update_ephem(
        ephem_id=ephem_id,
        sso_id=sso.sso_id,
        MPC_id=423,
        name="Diotima",
        time=time,
        position=position,
        flux=flux,
        session=db_client,
    )

    assert sso.sso_id == sso_id
    assert sso.name == "Diotima"
    assert sso.MPC_id == 423

    assert ephem.ephem_id == ephem_id
    assert ephem.sso_id == sso.sso_id
    assert ephem.MPC_id == 423
    assert ephem.name == "Diotima"
    assert ephem.time.unix == 1735776000.0
    assert ephem.position.ra.value == 0.0
    assert ephem.position.dec.value == 0.0
    assert ephem.flux == flux

    await core.delete_sso(sso_id, session=db_client)


@pytest.mark.asyncio
async def test_time_box(db_client):
    # Make three asteroids, on three trajectories, of which one will be in our box.
    # Our box will run from 0 to 2  and from t = 0 to t = 100.
    # Davida will be in the time-box
    # Diotima will overlap in time but not space
    # Ceres will overlap in space but not time
    sso_id_1 = (
        await core.create_sso(name="Davida", MPC_id=511, session=db_client)
    ).sso_id
    flux = 1.5 * u.mJy
    start_time = Time("2025-02-01T00:00:00.00")
    for i in range(10):
        position = ICRS(
            (1 + i) * u.deg, (1 + i) * u.deg
        )  # this is totally unphysical but who cares
        time = start_time + i * u.h
        await core.create_ephem(
            sso_id=sso_id_1,
            MPC_id=511,
            name="Davida",
            time=time,
            position=position,
            flux=flux,
            session=db_client,
        )

    sso_id_2 = (
        await core.create_sso(name="Diotima", MPC_id=423, session=db_client)
    ).sso_id
    flux = 0.5 * u.mJy
    for i in range(10):
        position = ICRS((1 + i) * u.deg, (1 + i) * u.deg)
        flux = (0.5 * i + 0.1) * u.mJy
        time = start_time + (11 + i) * u.h
        await core.create_ephem(
            sso_id=sso_id_2,
            MPC_id=423,
            name="Diotima",
            time=time,
            position=position,
            flux=flux,
            session=db_client,
        )

    sso_id_3 = (await core.create_sso(name="Ceres", MPC_id=1, session=db_client)).sso_id
    flux = 2.5 * u.mJy
    for i in range(10):
        position = ICRS((4 + i) * u.deg, (4 + i) * u.deg)
        flux = (2.5 * i + 0.1) * u.mJy
        time = start_time + i * u.h
        await core.create_ephem(
            sso_id=sso_id_3,
            MPC_id=1,
            name="Ceres",
            time=time,
            position=position,
            flux=flux,
            session=db_client,
        )

    lower_left = ICRS(0.0 * u.deg, 0.0 * u.deg)
    upper_right = ICRS(3.0 * u.deg, 3.0 * u.deg)
    t_min = start_time
    t_max = start_time + 5 * u.h
    ssos = await core.get_box_sso(
        lower_left=lower_left,
        upper_right=upper_right,
        t_min=t_min,
        t_max=t_max,
        session=db_client,
    )
    assert len(ssos) == 1
    assert ssos[0].name == "Davida"

    # Test box passing through RA=360 boundary
    lower_left = ICRS(358.0 * u.deg, 0.0 * u.deg)
    upper_right = ICRS(1.5 * u.deg, 1.5 * u.deg)
    t_min = start_time
    t_max = start_time + 5 * u.h
    ssos = await core.get_box_sso(
        lower_left=lower_left,
        upper_right=upper_right,
        t_min=t_min,
        t_max=t_max,
        session=db_client,
    )

    await core.delete_sso(sso_id_1, session=db_client)
    await core.delete_sso(sso_id_2, session=db_client)
    await core.delete_sso(sso_id_3, session=db_client)


@pytest.mark.asyncio
async def test_bad_id(db_client):
    with pytest.raises(ValueError):
        await core.get_sso(sso_id=uuid.create(), session=db_client)

    with pytest.raises(ValueError):
        await core.get_sso_name(sso_name="badName", session=db_client)

    with pytest.raises(ValueError):
        await core.get_sso_MPC_id(MPC_id=999999, session=db_client)

    with pytest.raises(ValueError):
        await core.get_ephem(ephem_id=uuid.create(), session=db_client)

    with pytest.raises(ValueError):
        await core.update_sso(
            sso_id=uuid.create(),
            name="Davida",
            MPC_id=511,
            session=db_client,
        )

    position = ICRS(1 * u.deg, 1 * u.deg)
    flux = 1 * u.mJy
    with pytest.raises(ValueError):
        await core.update_ephem(
            ephem_id=uuid.create(),
            session=db_client,
            sso_id=uuid.create(),
            name="Davida",
            MPC_id=511,
            time=Time("2025-01-01T00:00:00.00"),
            position=position,
            flux=flux,
        )

    with pytest.raises(ValueError):
        await core.delete_sso(sso_id=uuid.create(), session=db_client)

    with pytest.raises(ValueError):
        await core.delete_ephem(ephem_id=uuid.create(), session=db_client)
