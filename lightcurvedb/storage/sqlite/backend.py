"""Open the observation and catalog storage in one SQLite database."""

import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, closing

from lightcurvedb.config import Settings
from lightcurvedb.storage.parquet.analysis import PandasAnalysis
from lightcurvedb.storage.parquet.lightcurves import PandasLightcurves
from lightcurvedb.storage.prototype.backend import Backend
from lightcurvedb.storage.sqlite.candidates import SQLiteUnassignedSourceStorage
from lightcurvedb.storage.sqlite.connection import SQLiteConnection
from lightcurvedb.storage.sqlite.maps import SQLiteMapStorage
from lightcurvedb.storage.sqlite.measurements import (
    SQLiteCutoutStorage,
    SQLiteFluxStorage,
    SQLiteUnassignedFluxStorage,
)
from lightcurvedb.storage.sqlite.source import (
    SQLiteInstrumentStorage,
    SQLiteSourceStorage,
)


@asynccontextmanager
async def sqlite_backend(
    settings: Settings, *, initialize: bool = True
) -> AsyncIterator[Backend]:
    settings.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(SQLiteConnection(settings.sqlite_path)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        sources = SQLiteSourceStorage(connection)
        fluxes = SQLiteFluxStorage(connection)
        candidate_fluxes = SQLiteUnassignedFluxStorage(connection)
        backend = Backend(
            sources=sources,
            maps=SQLiteMapStorage(connection),
            instruments=SQLiteInstrumentStorage(connection),
            fluxes=fluxes,
            cutouts=SQLiteCutoutStorage(connection),
            lightcurves=PandasLightcurves(fluxes),
            analysis=PandasAnalysis(fluxes),
            unassigned_sources=SQLiteUnassignedSourceStorage(
                connection, candidate_fluxes
            ),
            unassigned_fluxes=candidate_fluxes,
        )
        if initialize:
            await backend.setup()
        yield backend
