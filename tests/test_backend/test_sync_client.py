"""Synchronous astronomy clients may have calls in flight when closing."""

import asyncio
from concurrent.futures import Future
from threading import Event, Thread

import pytest

from lightcurvedb.client.sync import StorageClient
from lightcurvedb.config import Settings
from lightcurvedb.models.source import Source


@pytest.fixture(autouse=True)
def setup_test_data():
    """These clients open their own in-memory databases."""


def test_close_finishes_outstanding_source_operation():
    client = StorageClient(Settings(backend_type="sqlite", sqlite_path=":memory:"))
    started = Event()
    completed = Future()
    source = Source(ra=12, dec=34)

    async def register():
        started.set()
        await asyncio.sleep(0.05)
        return await client.backend.sources.create(source)

    def submit():
        try:
            completed.set_result(client.call(register))
        except Exception as error:
            completed.set_exception(error)

    Thread(target=submit, daemon=True).start()
    assert started.wait(timeout=5)
    client.close()
    assert completed.result(timeout=5) == source.source_id
    with pytest.raises(RuntimeError, match="closed"):
        client.call(client.backend.sources.get_all)


def test_sync_calls_from_backend_loop_report_error():
    with StorageClient(
        Settings(backend_type="sqlite", sqlite_path=":memory:")
    ) as client:

        async def in_backend_loop():
            with pytest.raises(RuntimeError, match="Await"):
                client.call(client.backend.sources.get_all)
            with pytest.raises(RuntimeError, match="synchronous caller"):
                client.close()

        client.call(in_backend_loop)
