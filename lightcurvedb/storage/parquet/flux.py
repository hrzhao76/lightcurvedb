from __future__ import annotations

from collections import defaultdict
from io import BytesIO
from pathlib import Path
from typing import Iterable
from uuid import UUID

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from asyncer import asyncify
from typing_extensions import Literal
from uuid_extensions import uuid7

from lightcurvedb.models.exceptions import FluxMeasurementNotFoundException
from lightcurvedb.models.flux import FluxMeasurement
from lightcurvedb.storage.prototype.flux import ProvidesFluxMeasurementStorage


class PandasFluxMeasurementStorage(ProvidesFluxMeasurementStorage):
    def __init__(self, base_path: Path):
        if base_path.suffix == ".parquet":
            base_path = base_path.with_suffix("")

        self.base_path = base_path

        self._read_file = asyncify(self._read_file_sync)
        self._write_file = asyncify(self._write_file_sync)

    def _source_path(self, source_id: UUID) -> Path:
        return self.base_path / f"{source_id}.parquet"

    def _read_file_sync(self, source_id: UUID) -> pd.DataFrame | None:
        path = self._source_path(source_id)
        if not path.exists():
            return None
        parquet = pq.read_table(path)
        table = parquet.to_pandas()
        # Keep nested metadata lists JSON-serializable when pandas uses NumPy arrays.
        table["extra"] = parquet["extra"].to_pylist()
        return self._normalize_table(table)

    def _write_file_sync(self, source_id: UUID, table: pd.DataFrame) -> None:
        self.base_path.mkdir(parents=True, exist_ok=True)
        table.astype({"flags": "uint32", "flag_overrides": "uint32"}).to_parquet(
            self._source_path(source_id)
        )

    def _normalize_table(self, table: pd.DataFrame) -> pd.DataFrame:
        if "measurement_id" in table.columns:
            table = table.set_index("measurement_id")

        table.index = table.index.astype(str)

        if "source_id" in table.columns:
            table["source_id"] = table["source_id"].astype(str)

        if "time" in table.columns:
            table["time"] = pd.to_datetime(table["time"], utc=False)

        return table

    def _new_table(self, measurements: Iterable[FluxMeasurement]) -> pd.DataFrame:
        table = pd.DataFrame(
            [
                {
                    **measurement.model_dump(),
                    "measurement_id": str(measurement.measurement_id),
                    "source_id": str(measurement.source_id),
                }
                for measurement in measurements
            ]
        )

        table.set_index("measurement_id", inplace=True)

        return table

    async def setup(self) -> None:
        """
        Set up the flux storage system (e.g. create the tables).
        """
        self.base_path.mkdir(parents=True, exist_ok=True)

    async def create(self, measurement: FluxMeasurement) -> UUID:
        """
        Insert single measurement.
        """
        new_table = self._new_table([measurement])
        new_id = new_table.index.tolist()[0]

        if (table := await self._read_file(measurement.source_id)) is not None:
            new_table = pd.concat([table, new_table])

        await self._write_file(measurement.source_id, new_table)

        return UUID(new_id)

    async def get(self, measurement_id: UUID) -> FluxMeasurement:
        """
        Retrieve one measurement by scanning the per-source local files.
        """
        measurement_id = str(measurement_id)

        if not self.base_path.exists():
            raise FluxMeasurementNotFoundException("Measurement table not found")

        for path in self.base_path.glob("*.parquet"):
            source_id = UUID(path.stem)
            table = await self._read_file(source_id)

            if table is None or measurement_id not in table.index:
                continue

            data = table.loc[measurement_id].to_dict()
            data["measurement_id"] = measurement_id

            return FluxMeasurement.model_validate(data)

        raise FluxMeasurementNotFoundException(
            f"FluxMeasurement {measurement_id} not found"
        )

    async def get_all_for_source(self, source_id: UUID) -> list[FluxMeasurement]:
        """
        Retrieve all flux measurements for a given source.
        """
        if not self.base_path.exists():
            return []

        table = await self._read_file(source_id)
        if table is None:
            return []

        measurements = []
        for _, row in table.iterrows():
            data = row.to_dict()
            data["measurement_id"] = row.name
            measurements.append(FluxMeasurement.model_validate(data))

        return measurements

    async def create_batch(
        self,
        measurements: list[FluxMeasurement],
        bulk_insert_mode: Literal["unnest", "json", "csv"] | None = None,
    ) -> None:
        """
        Bulk insert
        """

        grouped_measurements = defaultdict(list)

        for measurement in measurements:
            grouped_measurements[measurement.source_id].append(measurement)

        for source_id, group in grouped_measurements.items():
            new_table = self._new_table(group)

            if (table := await self._read_file(source_id)) is not None:
                new_table = pd.concat([table, new_table])

            await self._write_file(source_id, new_table)

    def _parse_source_id(self, source_id: object) -> UUID:
        if isinstance(source_id, UUID):
            return source_id
        if isinstance(source_id, (bytes, bytearray, memoryview)):
            return UUID(bytes=bytes(source_id))
        return UUID(str(source_id))

    async def ingest_dataframe(
        self,
        parquet_bytes: BytesIO,
        parquet_ingest_mode: Literal["csv", "duckdb"] | None = None,
    ) -> None:
        """
        Bulk insert from a DataFrame, usually a transferred Parquet file.
        """
        table = pq.read_table(parquet_bytes)
        for name in ("flags", "flag_overrides"):
            if (
                name not in table.column_names
                or table[name].type != pa.uint32()
                or table[name].null_count
            ):
                raise ValueError(f"{name} must be a non-null uint32 Parquet column")
        df = table.to_pandas()

        df["source_id"] = [
            str(self._parse_source_id(source_id))
            for source_id in df["source_id"].tolist()
        ]

        if "extra" not in df.columns:
            df["extra"] = None

        for column in ["ra_uncertainty", "dec_uncertainty", "extra"]:
            df[column] = df[column].where(df[column].notna(), None)

        df["measurement_id"] = [str(uuid7()) for _ in range(len(df))]
        df.set_index("measurement_id", inplace=True)

        for source_id_str, group in df.groupby("source_id", sort=False):
            source_id = UUID(source_id_str)
            new_table = group

            if (current := await self._read_file(source_id)) is not None:
                new_table = pd.concat([current, new_table])

            await self._write_file(source_id, new_table)

    async def delete(self, measurement_id: UUID) -> None:
        """
        Delete a flux measurement by ID.
        """
        measurement_id = str(measurement_id)
        if not self.base_path.exists():
            return

        for path in self.base_path.glob("*.parquet"):
            source_id = UUID(path.stem)
            table = await self._read_file(source_id)
            if table is None:
                continue

            if measurement_id not in table.index:
                continue

            table.drop(measurement_id, axis=0, inplace=True)
            await self._write_file(source_id, table)
            return
