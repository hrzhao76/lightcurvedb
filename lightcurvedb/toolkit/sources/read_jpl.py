"""Asynchronous JPL ephemeris ingestion."""

from asyncio import to_thread
from pathlib import Path

from lightcurvedb.toolkit.sources.jplparquet import ingest_jpl_parquet_file
from socat.client.core import ClientBase


async def read_jpl(file_path: Path, client: ClientBase) -> None:
    """Load positions and fluxes into the supplied catalog."""
    await to_thread(ingest_jpl_parquet_file, client, file_path, monitored=False)
