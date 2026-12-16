"""
Test the core functions
"""

import astropy.units as u
import pytest
import uuid7 as uuid
from astropy.coordinates import ICRS

from socat import core


@pytest.mark.asyncio
async def test_add_and_retrieve(db_client):
    position = ICRS(1 * u.deg, 1 * u.deg)
    flux = 1.5 * u.mJy
    id = (
        await core.create_source(
            position=position, session=db_client, name="mySrc", flux=flux
        )
    ).source_id

    source = await core.get_source(id, session=db_client)

    assert source.source_id == id
    assert source.position.ra.value == 1.0
    assert source.position.dec.value == 1.0
    assert source.name == "mySrc"
    assert source.flux == flux

    await core.delete_source(id, session=db_client)


@pytest.mark.asyncio
async def test_box(db_client):
    position1 = ICRS(1.0 * u.deg, 1.0 * u.deg)
    position2 = ICRS(2.0 * u.deg, 2.0 * u.deg)
    position3 = ICRS(359.0 * u.deg, 1.0 * u.deg)
    flux1 = 1.5 * u.mJy
    flux2 = 2.5 * u.mJy
    flux3 = 3.5 * u.mJy
    id1 = (
        await core.create_source(
            position=position1,
            session=db_client,
            name="mySrc1",
            flux=flux1,
        )
    ).source_id
    id2 = (
        await core.create_source(
            position=position2,
            session=db_client,
            name="mySrc2",
            flux=flux2,
        )
    ).source_id
    id3 = (
        await core.create_source(
            position=position3,
            session=db_client,
            name="mySrc3",
            flux=flux3,
        )
    ).source_id

    # Test we recover both sources
    lower_left = ICRS(0.0 * u.deg, 0.0 * u.deg)
    upper_right = ICRS(3.0 * u.deg, 3.0 * u.deg)
    source_list = await core.get_box_fixed(
        lower_left=lower_left, upper_right=upper_right, session=db_client
    )

    id_list = [source.source_id for source in source_list]

    assert id1 in id_list
    assert id2 in id_list
    assert id3 not in id_list

    # Test we don't recover source not in box
    lower_left = ICRS(0.0 * u.deg, 0.0 * u.deg)
    upper_right = ICRS(1.5 * u.deg, 1.5 * u.deg)
    source_list = await core.get_box_fixed(
        lower_left=lower_left, upper_right=upper_right, session=db_client
    )

    id_list = [source.source_id for source in source_list]

    assert id1 in id_list
    assert id2 not in id_list
    assert id3 not in id_list

    # Test box passing through RA=360 boundary
    lower_left = ICRS(358.0 * u.deg, 0.0 * u.deg)
    upper_right = ICRS(1.5 * u.deg, 1.5 * u.deg)
    source_list = await core.get_box_fixed(
        lower_left=lower_left, upper_right=upper_right, session=db_client
    )

    id_list = [source.source_id for source in source_list]

    assert id1 in id_list
    assert id2 not in id_list
    assert id3 in id_list

    await core.delete_source(id1, session=db_client)
    await core.delete_source(id2, session=db_client)


@pytest.mark.asyncio
async def test_update(db_client):
    position = ICRS(0 * u.deg, 0 * u.deg)
    flux = 1.5 * u.mJy
    id = (
        await core.create_source(
            position=position,
            session=db_client,
            name="mySrc",
            flux=flux,
        )
    ).source_id

    position = ICRS(1 * u.deg, 1 * u.deg)
    source = await core.update_source(
        source_id=id,
        position=position,
        session=db_client,
    )
    assert source.source_id == id
    assert source.position.ra.value == 1.0
    assert source.position.dec.value == 1.0

    await core.delete_source(id, session=db_client)


@pytest.mark.asyncio
async def test_bad_id(db_client):
    with pytest.raises(ValueError):
        await core.get_source(source_id=uuid.create(), session=db_client)

    position = ICRS(1 * u.deg, 1 * u.deg)
    with pytest.raises(ValueError):
        await core.update_source(
            source_id=uuid.create(), position=position, session=db_client
        )

    with pytest.raises(ValueError):
        await core.delete_source(source_id=uuid.create(), session=db_client)
