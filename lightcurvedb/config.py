"""
Configuration for lightcurvedb.
"""

from __future__ import annotations

from contextlib import AbstractAsyncContextManager
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

if TYPE_CHECKING:
    from lightcurvedb.storage.prototype.backend import Backend


def get_backend(
    settings: Settings, **options: Any
) -> AbstractAsyncContextManager[Backend]:
    """
    Context manager to get a backend instance based on settings.
    """
    backend_type = settings.backend_type

    if backend_type == "postgres":
        from lightcurvedb.storage.postgres.backend import postgres_backend

        return postgres_backend(settings, **options)
    elif backend_type == "timescale":
        from lightcurvedb.storage.timescale.backend import timescale_backend

        return timescale_backend(settings, **options)
    elif backend_type == "parquet":
        from lightcurvedb.storage.parquet.backend import pandas_backend

        return pandas_backend(settings, **options)
    elif backend_type == "sqlite":
        from lightcurvedb.storage.sqlite.backend import sqlite_backend

        return sqlite_backend(settings, **options)


class Settings(BaseSettings):
    postgres_user: str = "postgres"
    postgres_password: str = "password"
    postgres_port: int = 5432
    postgres_host: str = "127.0.0.1"
    postgres_db: str = "lightcurvedb"

    parquet_base_path: Path = Path("./data")
    sqlite_path: Path = Path("lightcurvedb.sqlite")

    backend_type: Literal["postgres", "timescale", "parquet", "sqlite"] = "postgres"
    bulk_insert_mode: Literal["unnest", "json", "csv"] = "json"
    bulk_insert_mode_cutouts: Literal["text", "json", "csv", "rowwise"] | None = "json"
    parquet_ingest_mode: Literal["csv", "duckdb"] = "csv"

    model_config = SettingsConfigDict(env_prefix="LIGHTCURVEDB_")

    @property
    def database_url(self) -> str:
        return f"postgresql://{self.postgres_user}:{self.postgres_password}@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"

    @property
    def backend(self) -> AbstractAsyncContextManager[Backend]:
        return get_backend(self)


settings = Settings()
