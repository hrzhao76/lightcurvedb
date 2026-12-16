import pytest

from socat.client import mock
from socat.client.db import Client


@pytest.fixture
def database(tmp_path):
    return tmp_path / "socat.db"


@pytest.fixture
def db_client(database):
    return Client(db_url=f"sqlite:///{database}")


@pytest.fixture
def mock_client():
    return mock.Client()
