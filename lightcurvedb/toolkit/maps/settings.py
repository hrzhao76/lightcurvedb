"""Map product locations and access to the configured LightcurveDB catalog."""

import os
from functools import cached_property
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

from lightcurvedb.client.sync import StorageClient
from lightcurvedb.config import Settings as DatabaseSettings


class Settings(BaseSettings):
    """Local directories used to resolve paths stored in the map catalog."""

    model_config = SettingsConfigDict(env_prefix="MAPCAT_")

    depth_one_parent: Path = Path(os.environ.get("DEPTH_ONE_PARENT", "."))
    depth_one_coadd_parent: Path = Path(os.environ.get("DEPTH_ONE_COADD_PARENT", "."))
    atomic_parent: Path = Path(os.environ.get("ATOMIC_PARENT", "."))
    atomic_coadd_parent: Path = Path(os.environ.get("ATOMIC_COADD_PARENT", "."))

    @cached_property
    def client(self) -> StorageClient:
        """Use the configured LightcurveDB backend for this processing session."""
        return StorageClient(DatabaseSettings())

    @property
    def database_name(self) -> str:
        database = DatabaseSettings()
        if database.backend_type == "sqlite":
            return str(database.sqlite_path)
        if database.backend_type == "parquet":
            return str(database.parquet_base_path)
        return database.postgres_db


settings = Settings()
