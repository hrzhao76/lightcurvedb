import astropy.units as u
import numpy as np
import pytest
from astropy.coordinates import ICRS
from astropy.time import Time

from socat import core


def test_interpolation_across_zero_preserves_zero_flux(db_client):
    time = Time("2025-02-01")
    position = ICRS(359 * u.deg, 2 * u.deg)
    fixed = db_client.create_source(position=position, flux=0 * u.mJy)
    assert core.SourceGenerator(fixed).at_time(time)[1] == 0 * u.mJy

    sso = db_client.create_sso(name="Ceres", MPC_id=1)
    for hour, ra in ((0, 359), (2, 1)):
        db_client.create_ephem(
            name=sso.name,
            MPC_id=1,
            sso_id=sso.sso_id,
            time=time + hour * u.hour,
            position=ICRS(ra * u.deg, 2 * u.deg),
            flux=0 * u.mJy,
        )
    generator = db_client.get_source_generator(sso, time, time + 2 * u.hour)
    midpoint, flux = generator.at_time(time + 1 * u.hour)
    assert midpoint.separation(ICRS(0 * u.deg, 2 * u.deg)).deg < 1e-10
    assert flux == 0 * u.mJy


@pytest.mark.asyncio
async def test_gen(db_client):
    t_min = Time("2025-02-01T00:00:00.00")
    t_max = t_min + 1100 * u.s
    sso = await core.create_sso(name="Davida", MPC_id=511, session=db_client)

    position = ICRS(1 * u.deg, 1 * u.deg)
    source = await core.create_source(
        position,
        session=db_client,
        name="mySrc",
        flux=1.5 * u.mJy,
    )

    for i in range(10):
        position = ICRS(i * u.deg, 1.5 * i * u.deg)
        flux = (1.2 * i + 0.1) * u.mJy
        time = t_min + (100 * i) * u.s
        await core.create_ephem(
            sso_id=sso.sso_id,
            MPC_id=511,
            name="Davida",
            time=time,
            position=position,
            flux=flux,
            session=db_client,
        )

    ephem_list = await core.get_ephem_points(sso, t_min, t_max, session=db_client)

    for ephem in ephem_list:
        assert t_min <= ephem.time
        assert ephem.time <= t_max
    assert len(ephem_list) == 10

    # Test fixed source generator
    gen = core.SourceGenerator(
        source=source,
    )

    position, flux = gen.at_time(t=Time("2025-06-01T00:00:00.00"))

    assert position.ra.value == 1
    assert position.dec.value == 1
    assert flux.value == 1.5

    ephems = await core.get_ephem_points(sso, t_min, t_max, session=db_client)
    gen = core.SourceGenerator(
        sso,
        ephems=ephems,
    )

    position, flux = gen.at_time(Time("2025-02-01 00:04:10.000000"))

    assert position.ra.value == 2.5
    assert position.dec.value == 3.75
    assert np.isclose(flux.value, 3.1)

    # Check asking out of bounds doesn't work
    with pytest.raises(ValueError):
        gen.at_time(t_max + 100 * u.s)

    with pytest.raises(ValueError):
        gen = core.SourceGenerator(
            sso,
            ephems=None,
        )

    await core.delete_sso(sso.sso_id, session=db_client)
    await core.delete_source(source.source_id, session=db_client)


@pytest.mark.asyncio
async def test_get_box(db_client):
    t_min = Time("2025-02-01T00:00:00.00")
    t_max = t_min + 3 * u.h
    lower_left = ICRS(0 * u.deg, 0 * u.deg)
    upper_right = ICRS(4 * u.deg, 4 * u.deg)
    position_m1 = ICRS(1 * u.deg, 1 * u.deg)
    m1 = await core.create_source(
        position_m1,
        session=db_client,
        name="mySrc1",
        flux=1.5 * u.mJy,
    )

    position_m2 = ICRS(10 * u.deg, 10 * u.deg)
    m2 = await core.create_source(
        position_m2,
        session=db_client,
        name="mySrc2",
        flux=1.5 * u.mJy,
    )

    davida = await core.create_sso(name="Davida", MPC_id=511, session=db_client)

    for i in range(10):
        position = ICRS(i * u.deg, i * u.deg)
        flux = (1.2 * i + 0.1) * u.mJy
        time = t_min + i * u.h
        await core.create_ephem(
            sso_id=davida.sso_id,
            MPC_id=davida.MPC_id,
            name=davida.name,
            time=time,
            position=position,
            flux=flux,
            session=db_client,
        )

    diotima = await core.create_sso(name="Diotima", MPC_id=423, session=db_client)

    for i in range(10):
        position = ICRS(i * u.deg, i * u.deg)
        flux = (0.5 * i + 0.1) * u.mJy
        time = (
            t_min + -9 * u.h + i * u.h
        )  # Don't come into the box until after the end time of the box
        await core.create_ephem(
            sso_id=diotima.sso_id,
            MPC_id=diotima.MPC_id,
            name=diotima.name,
            time=time,
            position=position,
            flux=flux,
            session=db_client,
        )

    ceres = await core.create_sso(name="Ceres", MPC_id=1, session=db_client)

    for i in range(10):
        position = ICRS((i + 5) * u.deg, (i + 5) * u.deg)  # Never come into the box
        flux = (2.5 * i + 0.1) * u.mJy
        time = t_min + i * u.h
        await core.create_ephem(
            sso_id=ceres.sso_id,
            MPC_id=ceres.MPC_id,
            name=ceres.name,
            time=time,
            position=position,
            flux=flux,
            session=db_client,
        )

    sources: list[core.SourceGenerator] = await core.all_sources.get_box(
        t_min=t_min,
        t_max=t_max,
        lower_left=lower_left,
        upper_right=upper_right,
        session=db_client,
    )

    fixed_sources = [m1, m2]
    sso_sources = [davida, diotima, ceres]

    source_names = [gen.source.name for gen in sources]

    assert m1.name in source_names
    assert m2.name not in source_names
    assert davida.name in source_names
    assert diotima.name not in source_names
    assert ceres.name not in source_names

    for source in sso_sources:
        await core.delete_sso(source.sso_id, session=db_client)
    for source in fixed_sources:
        await core.delete_source(source.source_id, session=db_client)


@pytest.mark.asyncio
async def test_none_behavior(db_client):
    # Check that if we have a source with no flux, then the interp returns just ra/dec and not ra/dec/flux
    position = ICRS(1 * u.deg, 1 * u.deg)
    source = await core.create_source(
        position,
        session=db_client,
        name="mySrc",
        flux=None,
    )
    gen = core.SourceGenerator(
        source=source,
    )

    position, flux = gen.at_time(t=Time("2025-06-01T00:00:00.000000"))

    assert position.ra.value == 1
    assert position.dec.value == 1
    assert flux is None
    assert gen.flux_unit is None
    assert gen.do_flux is False

    await core.delete_source(source.source_id, session=db_client)

    sso = await core.create_sso(name="Davida", MPC_id=511, session=db_client)
    for i in range(10):
        position = ICRS(i * u.deg, 1.5 * i * u.deg)
        time = Time("2025-02-01T00:00:00.00") + (100 * i) * u.s
        await core.create_ephem(
            sso_id=sso.sso_id,
            MPC_id=511,
            name="Davida",
            time=time,
            position=position,
            flux=None,
            session=db_client,
        )

    ephems = await core.get_ephem_points(
        sso,
        Time("2025-01-01T00:00:00.00"),
        Time("2026-01-01T00:00:00.00"),
        session=db_client,
    )
    gen = core.SourceGenerator(source=sso, ephems=ephems)

    position, flux = gen.at_time(Time("2025-02-01 00:04:10.000000"))

    assert flux is None
    assert gen.flux_unit is None
    assert gen.do_flux is False

    await core.delete_sso(sso.sso_id, session=db_client)
