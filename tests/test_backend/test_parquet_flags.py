from datetime import UTC, datetime
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from lightcurvedb.models import FluxMeasurement
from lightcurvedb.simulation.cutouts import create_cutout
from lightcurvedb.storage.parquet.backend import generate_pandas_backend


@pytest.fixture(autouse=True)
def setup_test_data():
    """These tests use an isolated Parquet store."""


@pytest.mark.asyncio
async def test_parquet_round_trip_preserves_masks_and_metadata(tmp_path):
    backend = await generate_pandas_backend(tmp_path)
    measurement = FluxMeasurement(
        source_id=uuid4(),
        measurement_id=uuid4(),
        time=datetime.now(UTC),
        module="i1",
        frequency=90,
        ra=0,
        dec=0,
        ra_uncertainty=None,
        dec_uncertainty=None,
        flux=1,
        flux_err=0.1,
        extra={"flags": ["wide_fit"]},
        flags=0xFFFFFFFF,
        flag_overrides=0x80000000,
    )
    cutout = create_cutout(2, measurement).model_copy(
        update={"flags": 0x80000000, "flag_overrides": 1}
    )
    await backend.fluxes.create(measurement)
    await backend.cutouts.create(cutout)
    for folder, record in [("fluxes", measurement), ("cutouts", cutout)]:
        table = pq.read_table(tmp_path / folder / f"{measurement.source_id}.parquet")
        for name in ("flags", "flag_overrides"):
            assert table[name].type == pa.uint32()
            assert table[name].to_pylist() == [getattr(record, name)]

    for strategy in ("frequency", "instrument"):
        result = await backend.lightcurves.get_source_lightcurve(
            measurement.source_id, strategy
        )
        (curve,) = result.lightcurves.values()
        assert curve.model_dump(mode="json")["extra"] == [{"flags": ["wide_fit"]}]
