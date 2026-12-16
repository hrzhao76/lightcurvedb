from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from lightcurvedb.config import Settings
from lightcurvedb.storage.parquet.analysis import PandasAnalysis
from lightcurvedb.storage.parquet.cutout import PandasCutoutStorage
from lightcurvedb.storage.parquet.flux import PandasFluxMeasurementStorage
from lightcurvedb.storage.parquet.instrument import PandasInstrumentStorage
from lightcurvedb.storage.parquet.lightcurves import PandasLightcurves
from lightcurvedb.storage.parquet.maps import PandasMapStorage
from lightcurvedb.storage.parquet.source import PandasSourceStorage
from lightcurvedb.storage.parquet.unassigned_flux import (
    PandasUnassignedFluxMeasurementStorage,
)
from lightcurvedb.storage.parquet.unassigned_source import (
    PandasUnassignedSourceStorage,
)
from lightcurvedb.storage.prototype.backend import Backend


async def generate_pandas_backend(
    directory: Path, *, initialize: bool = True
) -> Backend:
    sources = PandasSourceStorage(directory / "sources.parquet")
    instruments = PandasInstrumentStorage(directory / "instruments.parquet")
    maps = PandasMapStorage(directory / "depth_one_maps.parquet")
    fluxes = PandasFluxMeasurementStorage(directory / "fluxes.parquet")
    cutouts = PandasCutoutStorage(directory / "cutouts.parquet")
    lightcurves = PandasLightcurves(flux_storage=fluxes)
    analysis = PandasAnalysis(flux_storage=fluxes)
    unassigned_fluxes = PandasUnassignedFluxMeasurementStorage(fluxes, cutouts)
    unassigned_sources = PandasUnassignedSourceStorage(
        sources.path,
        fluxes=fluxes,
        cutouts=cutouts,
    )

    backend = Backend(
        sources=sources,
        instruments=instruments,
        maps=maps,
        fluxes=fluxes,
        cutouts=cutouts,
        lightcurves=lightcurves,
        analysis=analysis,
        unassigned_sources=unassigned_sources,
        unassigned_fluxes=unassigned_fluxes,
    )

    if initialize:
        await backend.setup()

    return backend


@asynccontextmanager
async def pandas_backend(
    settings: Settings, *, initialize: bool = True
) -> AsyncIterator[Backend]:
    """
    Get a Pandas storage backend.
    """
    backend = await generate_pandas_backend(
        directory=settings.parquet_base_path, initialize=initialize
    )
    yield backend
