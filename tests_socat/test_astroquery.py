import pytest
from astropy import units as u
from astropy.table import Table
from astroquery.simbad import Simbad, SimbadClass
from pyvo.dal.exceptions import DALQueryError, DALServiceError

from socat.astroquery import get_source_info


@pytest.fixture
def simbad_outage(monkeypatch):
    preferred = Simbad.server
    hosts = []

    def lookup(client):
        hosts.append(client.server)
        if client.server == preferred:
            raise DALServiceError("Capabilities endpoint unavailable")
        return Table(
            {"main_id": ["M1"], "ra": [83.6] * u.deg, "dec": [22.0] * u.deg},
            masked=True,
        )

    def query_object(client, name):
        assert name == "M1"
        return lookup(client)

    def query_region(client, position, radius):
        assert position.ra.deg == 83.6
        assert position.dec.deg == 22.0
        assert radius == 3 * u.arcmin
        return lookup(client)

    monkeypatch.setattr(SimbadClass, "query_object", query_object)
    monkeypatch.setattr(SimbadClass, "query_region", query_region)
    yield
    assert hosts[0] == preferred and len(set(hosts)) == 2
    assert Simbad.server == preferred


@pytest.mark.parametrize("catalog", ["db_client", "mock_client"])
def test_simbad_name_uses_available_mirror(request, catalog, simbad_outage):
    client = request.getfixturevalue(catalog)
    source = client.create_name(name="M1", astroquery_service="Simbad")
    assert source.position.ra.deg == 83.6
    assert source.position.dec.deg == 22.0
    client.delete_source(source_id=source.source_id)


@pytest.mark.parametrize("bad_query", [False, True])
async def test_simbad_query_result_is_final(monkeypatch, bad_query):
    hosts = []

    def query_object(client, name):
        hosts.append(client.server)
        if bad_query:
            raise DALQueryError("Invalid query")
        return Table({"ra": [] * u.deg, "dec": [] * u.deg})

    monkeypatch.setattr(SimbadClass, "query_object", query_object)
    if bad_query:
        with pytest.raises(DALQueryError):
            await get_source_info("unknown", "Simbad")
    else:
        assert await get_source_info("unknown", "Simbad") == {"ra": None, "dec": None}
    assert hosts == [Simbad.server]
