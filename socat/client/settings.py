"""
Client connection settings for socat.
"""

import pickle
from pathlib import Path
from typing import Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class SOCatClientSettings(BaseSettings):
    client_type: Literal["http", "pickle", "db"] = "db"

    # Pickle
    pickle_path: Path | None = None
    "The serialized mock client for socat."

    # HTTP
    hostname: str | None = None
    ingest_hostname: str | None = None
    bearer_token: SecretStr | None = None

    model_config: SettingsConfigDict = {"env_prefix": "socat_client_"}

    @model_validator(mode="after")
    def select_pickle_path(self):
        if self.pickle_path is not None and "client_type" not in self.model_fields_set:
            self.client_type = "pickle"
        return self

    def _pickle_client(self):
        """Open a full catalog client or the object and ephemeris export from JPL/MPC."""
        with open(self.pickle_path, "rb") as handle:
            catalog = pickle.load(handle)
        if isinstance(catalog, dict):
            from .mock import Client

            return Client(solar_system=catalog["solar_system"], ephem=catalog["ephem"])
        return catalog

    def _db_client(self):
        from .db import Client

        return Client()

    @property
    def client(self):
        if self.client_type == "pickle":
            return self._pickle_client()
        if self.client_type == "db":
            return self._db_client()
        from .http import Client

        if self.hostname is None:
            raise ValueError("SOCAT_CLIENT_HOSTNAME is required for the HTTP client")
        return Client(
            self.hostname,
            ingest_hostname=self.ingest_hostname,
            bearer_token=self.bearer_token.get_secret_value()
            if self.bearer_token
            else None,
        )
