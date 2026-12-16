"""Use a native asynchronous backend from synchronous science clients."""

import asyncio
from collections.abc import Callable, Coroutine
from concurrent.futures import wait
from contextlib import AbstractContextManager, ExitStack
from threading import Lock, Thread, current_thread
from typing import Any
from weakref import finalize

from lightcurvedb.config import Settings, get_backend


class StorageClient(AbstractContextManager):
    """Keep one backend and its event loop open across synchronous operations."""

    def __init__(self, settings: Settings, **backend_options):
        self.loop = asyncio.new_event_loop()
        self.thread = Thread(target=self.loop.run_forever, daemon=True)
        self.lock = Lock()
        self.pending = set()
        with ExitStack() as resources:
            resources.callback(self.loop.close)
            self.thread.start()
            resources.callback(self.thread.join)
            resources.callback(self.loop.call_soon_threadsafe, self.loop.stop)
            context = get_backend(settings, **backend_options)
            self.backend = asyncio.run_coroutine_threadsafe(
                context.__aenter__(), self.loop
            ).result()
            resources.callback(
                lambda loop=self.loop: asyncio.run_coroutine_threadsafe(
                    context.__aexit__(None, None, None), loop
                ).result()
            )
            self.cleanup = finalize(
                self, self.drain, self.lock, self.pending, resources.pop_all()
            )

    @staticmethod
    def drain(lock, pending, resources):
        with lock:
            active = tuple(pending)
        wait(active)
        resources.close()

    def call(
        self,
        operation: Callable[..., Coroutine[Any, Any, Any]],
        *args: object,
        **kwargs: object,
    ) -> Any:
        """Run a storage operation on the connection's owning loop."""
        if current_thread() is self.thread:
            raise RuntimeError("Await storage operations directly on the backend loop")
        with self.lock:
            if not self.cleanup.alive:
                raise RuntimeError("The storage client is closed")
            result = asyncio.run_coroutine_threadsafe(
                operation(*args, **kwargs), self.loop
            )
            self.pending.add(result)
        try:
            return result.result()
        finally:
            with self.lock:
                self.pending.discard(result)

    def close(self):
        """Finish outstanding operations and release the native backend."""
        if current_thread() is self.thread:
            raise RuntimeError("Close the storage client from its synchronous caller")
        self.cleanup()

    def __exit__(self, *exc):
        self.close()
