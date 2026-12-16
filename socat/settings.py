from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

from lightcurvedb.config import Settings as LightcurveDBSettings


class Settings(BaseSettings):
    database_name: str = "socat.db"
    database_type: Literal["sqlite", "postgresql"] = "sqlite"

    model_config: SettingsConfigDict = {
        "env_prefix": "socat_model_",
    }

    @property
    def database_url(self) -> str:
        """Native connection URL for the configured catalog."""
        if self.database_name.startswith(
            ("postgresql://", "postgres://", "sqlite:///")
        ):
            return self.database_name
        if self.database_type == "sqlite":
            return f"sqlite:///{self.database_name}"
        return f"postgresql://{self.database_name}"


settings = Settings()


def catalog_settings(
    db_url: str | None = None,
) -> tuple[LightcurveDBSettings, str | None]:
    """Resolve the backend settings and any explicit native connection URL."""
    if db_url is None:
        legacy = Settings()
        if not legacy.model_fields_set:
            return LightcurveDBSettings(), None
        db_url = legacy.database_url
    if db_url.startswith("sqlite:///"):
        return (
            LightcurveDBSettings(
                backend_type="sqlite",
                sqlite_path=db_url.removeprefix("sqlite:///"),
            ),
            db_url,
        )
    if not db_url.startswith(("postgresql://", "postgres://")):
        raise ValueError("Expected a SQLite or PostgreSQL catalog URL")
    return LightcurveDBSettings(backend_type="postgres"), db_url
